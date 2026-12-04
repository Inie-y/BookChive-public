import type { AdminOperation } from "../adminApi"
import { Modal, ModalBody, ModalFoot } from "../../../components/Modal"

export function DangerConfirmModal({ op, onConfirm, onCancel }: {
  op: AdminOperation
  onConfirm: () => void
  onCancel: () => void
}) {
  const label = op.titleEn
  const desc = op.descEn

  return (
    <Modal onClose={onCancel} title={label} size="sm">
      <ModalBody>
        <p className="p p--soft p--compact">{desc}</p>
      </ModalBody>
      <ModalFoot>
        <button type="button" className="btn" onClick={onCancel}>
          {"Cancel"}
        </button>
        <button type="button" className="btn btn--strong" onClick={onConfirm}>
          {"Execute"}
        </button>
      </ModalFoot>
    </Modal>
  )
}

// Kept for design/screens/admin/components/PlatformSection.tsx, which reads
// its own job's structured diag result directly by job_id (GET
// /api/jobs/<job_id>/result) rather than through this module -- see DEVLOG
// [Admin work-log removal] for why the [POSTYPE_JSON]-marker/log-panel
// parsing this type used to support was removed.
export type PostypeDiagReport = {
  loginSignals: string[]
  adultSignals: string[]
  expectedEmailFound: boolean | null
  accessError: string | null
  bodyChars: number
}
