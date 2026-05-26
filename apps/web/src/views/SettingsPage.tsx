import { Database, FolderKanban, HardDrive, Users } from "lucide-react"
import { useEffect, useState } from "react"

import { useSearchParams } from "@/lib/react-router-compat"
import { UsersPanel } from "@/views/UsersPage"
import { LibrariesTab } from "@/views/settings/LibrariesTab"
import { ScrapingTab } from "@/views/settings/ScrapingTab"
import { WebDAVTab } from "@/views/settings/WebDAVTab"

const settingsPanels = [
  { key: "media", label: "媒体库", icon: FolderKanban },
  { key: "webdav", label: "WebDAV", icon: HardDrive },
  { key: "tasks", label: "任务", icon: Database },
  { key: "users", label: "用户", icon: Users },
]

export default function SettingsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const tab = searchParams.get("tab") || "media"
  const [activePanel, setActivePanel] = useState(settingsPanels.some((item) => item.key === tab) ? tab : "media")

  useEffect(() => {
    if (settingsPanels.some((item) => item.key === tab)) setActivePanel(tab)
  }, [tab])

  const changePanel = (key: string) => {
    setActivePanel(key)
    setSearchParams({ tab: key }, { replace: true })
  }

  return (
    <section className="admin-page reveal">
      <div className="template-container admin-narrow">
        <div className="admin-workbench-head">
          <h1>管理</h1>
          <div className="admin-segments" role="tablist" aria-label="管理分类">
            {settingsPanels.map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={activePanel === key}
                onClick={() => changePanel(key)}
                className={activePanel === key ? "active" : ""}
              >
                <Icon />
                <span>{label}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="admin-workbench-panel">
          {activePanel === "media" && <LibrariesTab />}
          {activePanel === "webdav" && <WebDAVTab />}
          {activePanel === "tasks" && <ScrapingTab />}
          {activePanel === "users" && <UsersPanel />}
        </div>
      </div>
    </section>
  )
}
