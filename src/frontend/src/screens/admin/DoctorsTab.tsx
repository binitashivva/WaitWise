import { useState, type FormEvent } from "react";
import * as api from "../../api/endpoints";
import type { Doctor } from "../../api/types";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { useAction } from "../../hooks/useAction";
import { usePolledQuery } from "../../hooks/usePolledQuery";
import { ActionOutcome, useReloadAfter, type TabProps } from "./ActionOutcome";

export function DoctorsTab({ active, connectionLost }: TabProps) {
  const doctors = usePolledQuery(["admin-doctors"], api.adminDoctors, { enabled: active });
  const specialties = usePolledQuery(["specialties"], api.specialties, { enabled: active });
  const [confirm, setConfirm] = useState<Doctor | null>(null);
  const [doctorId, setDoctorId] = useState("");
  const [specialization, setSpecialization] = useState("");

  const create = useAction(
    async (_id: string, newId: string, kind: string) => {
      const doctor = await api.createDoctor(newId, kind);
      setDoctorId((typed) => (typed === newId ? "" : typed));
      return doctor;
    },
    { retry: false },
  );
  const change = useAction(
    (_id: string, id: string, on: boolean) => api.setDoctorActive(id, on),
    { retry: false },
  );
  useReloadAfter(create.state.status, doctors.refetchNow);
  useReloadAfter(change.state.status, doctors.refetchNow);

  const busy = (status: string) => status === "pending" || status === "unknown";
  const changeBlocked = connectionLost || busy(change.state.status);

  return (
    <>
      <ActionOutcome action={create} />
      <ActionOutcome action={change} />

      <section className="panel">
        <h2>Doctors</h2>
        {!doctors.data && <p>{doctors.isError ? "Could not load the doctors." : "Loading…"}</p>}
        {doctors.data && (
          <table className="queue-table">
            <thead>
              <tr>
                <th>Doctor</th>
                <th>Specialization</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {doctors.data.map((doctor) => (
                <tr key={doctor.doctor_id} data-testid={`doctor-row-${doctor.doctor_id}`}>
                  <td>{doctor.doctor_id}</td>
                  <td>{doctor.specialization}</td>
                  <td>{doctor.active ? "Active" : "Inactive"}</td>
                  <td>
                    <button type="button" disabled={changeBlocked}
                      onClick={() => setConfirm(doctor)}>
                      {doctor.active ? "Deactivate" : "Activate"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h2>Add a doctor</h2>
        <p>
          A new doctor has no working hours yet: set them under Working hours. Their estimates are
          rough, because the prediction models do not know them. A specialization cannot be changed
          later.
        </p>
        <form
          aria-label="Add a doctor"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            create.start(`New doctor ${doctorId}`, doctorId, specialization);
          }}
        >
          <label>
            Doctor ID (capital letters, digits and dashes)
            <input value={doctorId} pattern="[A-Z0-9\-]{3,32}" required
              onChange={(e) => setDoctorId(e.target.value.toUpperCase())} />
          </label>
          <label>
            Specialization
            <select value={specialization} required
              onChange={(e) => setSpecialization(e.target.value)}>
              <option value="">Choose a specialization</option>
              {(specialties.data ?? []).map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
          <button type="submit" className="primary"
            disabled={connectionLost || busy(create.state.status) || !doctorId || !specialization}>
            Add doctor
          </button>
        </form>
      </section>

      {confirm && (
        <ConfirmDialog
          title={`${confirm.active ? "Deactivate" : "Activate"} ${confirm.doctor_id}?`}
          message={confirm.active
            ? "No new bookings or walk-ins. Patients already in the queue are still handled."
            : "The doctor takes bookings and walk-ins again."}
          confirmLabel={confirm.active ? "Deactivate" : "Activate"}
          confirmDisabled={changeBlocked}
          onCancel={() => setConfirm(null)}
          onConfirm={() => {
            change.start(`Doctor ${confirm.doctor_id}`, confirm.doctor_id, !confirm.active);
            setConfirm(null);
          }}
        />
      )}
    </>
  );
}
