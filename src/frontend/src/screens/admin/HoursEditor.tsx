import { useState, type FormEvent } from "react";
import type { Hours } from "../../api/types";

/** The fields start from `initial` once, when the editor opens: later refreshes do not reach
 * them. `usual` is given for a single date: the usual hours of its weekday. */
export function HoursEditor({ title, initial, usual, blocked, onSave, onCancel }: {
  title: string;
  initial: Hours | null;
  usual?: Hours | null;
  blocked: boolean;
  onSave: (hours: Hours | null) => void;
  onCancel: () => void;
}) {
  const [off, setOff] = useState(initial === null);
  const [start, setStart] = useState(initial?.shift_start ?? "");
  const [end, setEnd] = useState(initial?.shift_end ?? "");
  const [breaks, setBreaks] = useState<[string, string][]>(initial?.breaks ?? []);
  const complete = off || Boolean(start && end && breaks.every(([a, b]) => a && b));

  function setBreak(index: number, side: 0 | 1, value: string) {
    setBreaks((all) =>
      all.map((pair, i) => {
        if (i !== index) return pair;
        return side === 0 ? [value, pair[1]] : [pair[0], value];
      }),
    );
  }

  function fill(hours: Hours | null) {
    setOff(hours === null);
    setStart(hours?.shift_start ?? "");
    setEnd(hours?.shift_end ?? "");
    setBreaks(hours?.breaks ?? []);
  }

  return (
    <form
      className="admin-form"
      aria-label={title}
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        onSave(off ? null : { shift_start: start, shift_end: end, breaks });
      }}
    >
      <h3>{title}</h3>
      {usual !== undefined && (
        <p className="hint">
          This date gets its own hours. Later changes to the usual week will not reach it.
        </p>
      )}
      <label className="check-label">
        <input type="checkbox" checked={off} onChange={(e) => setOff(e.target.checked)} />
        Day off
      </label>
      {!off && (
        <>
          <div className="break-row">
            <label>
              Shift starts
              <input type="time" value={start} onChange={(e) => setStart(e.target.value)} />
            </label>
            <label>
              Shift ends
              <input type="time" value={end} onChange={(e) => setEnd(e.target.value)} />
            </label>
          </div>
          {breaks.map(([from, to], i) => (
            <div className="break-row" key={i}>
              <label>
                Break {i + 1} starts
                <input type="time" value={from} onChange={(e) => setBreak(i, 0, e.target.value)} />
              </label>
              <label>
                Break {i + 1} ends
                <input type="time" value={to} onChange={(e) => setBreak(i, 1, e.target.value)} />
              </label>
              <button type="button"
                onClick={() => setBreaks((all) => all.filter((_, j) => j !== i))}>
                Remove break {i + 1}
              </button>
            </div>
          ))}
          <button type="button" onClick={() => setBreaks((all) => [...all, ["", ""]])}>
            Add a break
          </button>
        </>
      )}
      <div className="row-actions">
        <button type="submit" className="primary" disabled={blocked || !complete}>
          Save hours
        </button>
        {usual !== undefined && (
          <button type="button" onClick={() => fill(usual)}>
            Use the usual hours
          </button>
        )}
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}
