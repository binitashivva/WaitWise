// The patient page's own entry: nothing of the staff app is imported here.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { codeFromPath } from "./api";
import { PatientPage } from "./PatientPage";
import "./patient.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <PatientPage code={codeFromPath(window.location.pathname)} />
  </StrictMode>,
);
