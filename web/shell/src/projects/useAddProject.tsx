import { useState } from "react";
import { AddProjectDialog } from "./AddProjectDialog";

export function useAddProject() {
  const [open, setOpen] = useState(false);
  return { open: () => setOpen(true), dialog: open ? <AddProjectDialog onClose={() => setOpen(false)} /> : null };
}
