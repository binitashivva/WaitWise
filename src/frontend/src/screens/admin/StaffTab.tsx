import { useEffect, useState, type FormEvent } from "react";
import { ApiError, UnknownResultError } from "../../api/client";
import * as api from "../../api/endpoints";
import type { AdminUser, Doctor, Role, UserChanges } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { useAction } from "../../hooks/useAction";
import { usePolledQuery } from "../../hooks/usePolledQuery";
import { ActionOutcome, useReloadAfter, type TabProps } from "./ActionOutcome";

const ROLES: Role[] = ["Reception", "Nurse", "Doctor", "Admin"];
const OWN_NOTICE = "You changed your own account, so you were signed out. Please sign in again.";
const OWN_WARNING = "This is your own account. You will be signed out.";
const OTHER_WARNING = "This person will be signed out.";

type Form = { kind: "role" | "password"; user: AdminUser; opened: number } | null;
type Confirm = {
  title: string;
  message: string;
  label: string;
  user: AdminUser;
  changes: UserChanges;
} | null;

export function StaffTab({ active, connectionLost }: TabProps) {
  const { identity, expectSignOut, endOwnSession } = useAuth();
  const users = usePolledQuery(["admin-users"], api.adminUsers, { enabled: active });
  const doctors = usePolledQuery(["admin-doctors"], api.adminDoctors, { enabled: active });
  // The open form and dialog keep their own copy of the account: a refresh cannot change them.
  const [form, setForm] = useState<Form>(null);
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [createdName, setCreatedName] = useState<string | null>(null);

  const create = useAction(
    async (_id: string, body: Parameters<typeof api.createUser>[0]) => {
      const user = await api.createUser(body);
      setCreatedName(body.username);
      return user;
    },
    { retry: false },
  );

  const update = useAction(
    async (_id: string, userId: number, changes: UserChanges, own: boolean) => {
      const signsOut =
        own && (changes.password !== undefined || changes.role !== undefined ||
          changes.active === false);
      // The session can end before the answer arrives: say why in advance.
      if (signsOut) expectSignOut(OWN_NOTICE);
      try {
        const user = await api.updateUser(userId, changes);
        if (signsOut) endOwnSession(OWN_NOTICE);
        return user;
      } catch (error) {
        if (signsOut && error instanceof UnknownResultError) {
          // The answer was lost: the session itself shows whether the change was made.
          await api.me(true).then(
            () => expectSignOut(null),
            (failure) => {
              if (failure instanceof ApiError && failure.status === 401) endOwnSession(OWN_NOTICE);
            },
          );
        } else if (signsOut) {
          expectSignOut(null);
        }
        throw error;
      }
    },
    { retry: false },
  );

  useReloadAfter(create.state.status, users.refetchNow);
  useReloadAfter(update.state.status, users.refetchNow);

  // Leaving the tab closes the forms, so no typed password is left behind.
  useEffect(() => {
    if (!active) {
      setForm(null);
      setConfirm(null);
    }
  }, [active]);

  const isOwn = (user: AdminUser) => user.username === identity?.username;
  const busy = (status: string) => status === "pending" || status === "unknown";
  const updateBlocked = connectionLost || busy(update.state.status);
  const warningFor = (user: AdminUser) => (isOwn(user) ? OWN_WARNING : OTHER_WARNING);

  function open(kind: "role" | "password", user: AdminUser) {
    setForm((previous) => ({ kind, user, opened: (previous?.opened ?? 0) + 1 }));
  }

  return (
    <>
      <ActionOutcome action={create} />
      <ActionOutcome
        action={update}
        check={update.state.status === "unknown" && update.state.label.startsWith("Password")
          ? "History" : "the list"}
      />

      <section className="panel">
        <h2>Staff accounts</h2>
        {!users.data && <p>{users.isError ? "Could not load the accounts." : "Loading…"}</p>}
        {users.data && (
          <table className="queue-table">
            <thead>
              <tr>
                <th>Username</th>
                <th>Role</th>
                <th>Linked doctor</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {users.data.map((user) => (
                <tr key={user.id} data-testid={`user-row-${user.username}`}>
                  <td>
                    {user.username}
                    {isOwn(user) && <span className="tag">you</span>}
                  </td>
                  <td>{user.role}</td>
                  <td>{user.doctor_id ?? "—"}</td>
                  <td>{user.active ? "Active" : "Inactive"}</td>
                  <td>
                    <div className="row-actions">
                      <button type="button" disabled={updateBlocked}
                        onClick={() => open("role", user)}>
                        Change role
                      </button>
                      <button type="button" disabled={updateBlocked}
                        onClick={() => open("password", user)}>
                        Set password
                      </button>
                      <button
                        type="button"
                        disabled={updateBlocked}
                        onClick={() =>
                          setConfirm({
                            title: `${user.active ? "Deactivate" : "Activate"} ${user.username}?`,
                            message: user.active
                              ? warningFor(user)
                              : "They will be able to sign in again.",
                            label: user.active ? "Deactivate" : "Activate",
                            user,
                            changes: { active: !user.active },
                          })
                        }
                      >
                        {user.active ? "Deactivate" : "Activate"}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {form?.kind === "role" && (
          <RoleForm
            key={form.opened}
            user={form.user}
            own={isOwn(form.user)}
            doctors={doctors.data ?? []}
            blocked={updateBlocked}
            onCancel={() => setForm(null)}
            onSave={(role, doctorId) =>
              setConfirm({
                title: `Change the role of ${form.user.username}?`,
                message: warningFor(form.user),
                label: "Change",
                user: form.user,
                // Role and linked doctor always go together.
                changes: { role, doctor_id: doctorId },
              })
            }
          />
        )}
        {form?.kind === "password" && (
          <PasswordForm
            key={form.opened}
            user={form.user}
            own={isOwn(form.user)}
            blocked={updateBlocked}
            onCancel={() => setForm(null)}
            onSave={(password) =>
              setConfirm({
                title: `Set a new password for ${form.user.username}?`,
                message: warningFor(form.user),
                label: "Set password",
                user: form.user,
                changes: { password },
              })
            }
          />
        )}
      </section>

      <CreateForm
        active={active}
        doctors={doctors.data ?? []}
        createdName={createdName}
        blocked={connectionLost || busy(create.state.status)}
        onCreate={(body) => create.start(`New account ${body.username}`, body)}
      />

      {confirm && (
        <ConfirmDialog
          title={confirm.title}
          message={confirm.message}
          confirmLabel={confirm.label}
          confirmDisabled={updateBlocked}
          onCancel={() => setConfirm(null)}
          onConfirm={() => {
            const { user, changes } = confirm;
            const what = changes.password !== undefined ? "Password of" : "Account";
            update.start(`${what} ${user.username}`, user.id, changes, isOwn(user));
            setConfirm(null);
            setForm(null);
          }}
        />
      )}
    </>
  );
}

function DoctorSelect({ doctors, value, onChange }: {
  doctors: Doctor[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label>
      Linked doctor
      <select value={value} onChange={(e) => onChange(e.target.value)} required>
        <option value="">Choose a doctor</option>
        {doctors.map((d) => (
          <option key={d.doctor_id} value={d.doctor_id}>
            {d.doctor_id} ({d.specialization})
          </option>
        ))}
      </select>
    </label>
  );
}

function RoleForm({ user, own, doctors, blocked, onSave, onCancel }: {
  user: AdminUser;
  own: boolean;
  doctors: Doctor[];
  blocked: boolean;
  onSave: (role: Role, doctorId: string | null) => void;
  onCancel: () => void;
}) {
  const [role, setRole] = useState<Role>(user.role);
  const [doctorId, setDoctorId] = useState(user.doctor_id ?? "");
  const linked = role === "Doctor" ? doctorId || null : null;
  const unchanged = role === user.role && linked === user.doctor_id;

  return (
    <form
      className="admin-form"
      aria-label={`Role of ${user.username}`}
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        onSave(role, linked);
      }}
    >
      <h3>Role of {user.username}</h3>
      {own && <p className="hint">{OWN_WARNING}</p>}
      <label>
        New role
        <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
          {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
      </label>
      {role === "Doctor" && (
        <DoctorSelect doctors={doctors} value={doctorId} onChange={setDoctorId} />
      )}
      <div className="row-actions">
        <button type="submit" className="primary"
          disabled={blocked || unchanged || (role === "Doctor" && !doctorId)}>
          Save role
        </button>
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

/** Two password fields that must match. */
function PasswordFields({ first, second, setFirst, setSecond }: {
  first: string;
  second: string;
  setFirst: (value: string) => void;
  setSecond: (value: string) => void;
}) {
  return (
    <>
      <label>
        Password (12 to 128 characters)
        <input type="password" autoComplete="new-password" value={first}
          onChange={(e) => setFirst(e.target.value)} required />
      </label>
      <label>
        Repeat the password
        <input type="password" autoComplete="new-password" value={second}
          onChange={(e) => setSecond(e.target.value)} required />
      </label>
      {second && first !== second && <p className="hint">The passwords are not the same.</p>}
    </>
  );
}

function PasswordForm({ user, own, blocked, onSave, onCancel }: {
  user: AdminUser;
  own: boolean;
  blocked: boolean;
  onSave: (password: string) => void;
  onCancel: () => void;
}) {
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");

  return (
    <form
      className="admin-form"
      aria-label={`New password for ${user.username}`}
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        onSave(first);
        setFirst("");
        setSecond("");
      }}
    >
      <h3>New password for {user.username}</h3>
      {own && <p className="hint">{OWN_WARNING}</p>}
      <PasswordFields first={first} second={second} setFirst={setFirst} setSecond={setSecond} />
      <div className="row-actions">
        <button type="submit" className="primary"
          disabled={blocked || !first || first !== second}>
          Set password
        </button>
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

function CreateForm({ active, doctors, createdName, blocked, onCreate }: {
  active: boolean;
  doctors: Doctor[];
  createdName: string | null;
  blocked: boolean;
  onCreate: (body: Parameters<typeof api.createUser>[0]) => boolean;
}) {
  const [username, setUsername] = useState("");
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const [role, setRole] = useState<Role>("Reception");
  const [doctorId, setDoctorId] = useState("");

  // The form stays mounted on other tabs: no typed password is left in it.
  useEffect(() => {
    if (!active) {
      setFirst("");
      setSecond("");
    }
  }, [active]);

  // Empty the name once that account exists, unless another is already being typed.
  useEffect(() => {
    if (createdName !== null) setUsername((typed) => (typed === createdName ? "" : typed));
  }, [createdName]);

  return (
    <section className="panel">
      <h2>New account</h2>
      <form
        aria-label="New account"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          const sent = onCreate({
            username,
            password: first,
            role,
            doctor_id: role === "Doctor" ? doctorId : null,
          });
          if (!sent) return;
          setFirst(""); // a password is not kept once it is sent
          setSecond("");
        }}
      >
        <label>
          Username
          <input value={username} autoComplete="off"
            onChange={(e) => setUsername(e.target.value)} required />
        </label>
        <PasswordFields first={first} second={second} setFirst={setFirst} setSecond={setSecond} />
        <label>
          Role
          <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </label>
        {role === "Doctor" && (
          <DoctorSelect doctors={doctors} value={doctorId} onChange={setDoctorId} />
        )}
        <button type="submit" className="primary"
          disabled={blocked || !username || !first || first !== second ||
            (role === "Doctor" && !doctorId)}>
          Create account
        </button>
      </form>
    </section>
  );
}
