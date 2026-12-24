import { useOwnerProfile, useSaveOwnerProfile } from "../api/memories";
import { PaneHead } from "../frame/Page";
import { EditableDoc } from "../ui/EditableDoc";

/** What every Bot knows about the owner. */
export function ProfilePane({ back }: { back?: () => void }) {
  const profile = useOwnerProfile().data;
  const save = useSaveOwnerProfile().mutateAsync;
  return (
    <>
      <PaneHead title="个人资料" back={back} />
      {profile ? (
        <EditableDoc text={profile.body_md} name="USER.md" onSave={save}>
          <p className="path">
            <span>所有 Bot 共用</span>
            <span className="mono">{profile.path}</span>
          </p>
        </EditableDoc>
      ) : (
        <div className="pb">
          <span className="spin" />
        </div>
      )}
    </>
  );
}
