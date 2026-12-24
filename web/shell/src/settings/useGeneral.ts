import { useGeneralSettings } from "../api/queries";
import { useSaveGeneral, type GeneralUpdate } from "../api/settings";
import { useShell } from "../frame/shell";

/** The general settings, and changing a part of them; a refusal says so and changes nothing. */
export function useGeneral() {
  const shell = useShell();
  const save = useSaveGeneral().mutateAsync;
  return {
    general: useGeneralSettings().data,
    change: async (part: GeneralUpdate) => {
      try {
        await save(part);
        return true;
      } catch (error) {
        shell.failed(error, "保存失败，请重试");
        return false;
      }
    },
  };
}
