import type { AdminOperation } from "../adminApi"
import { StagedImportPanel } from "../components/StagedImport"

export function CrawlTab(_props: {
  busyId: string
  runOp: (op: AdminOperation) => Promise<string | undefined>
  setToast: (s: string) => void
}) {
  return (
    <div className="adm-crawl-tab col-scroll">
      <div className="col col--narrow">
        <section className="adm-crawl-section">
          <h2 className="title-group">{"Import"}</h2>
          <StagedImportPanel />
        </section>
      </div>
    </div>
  )
}
