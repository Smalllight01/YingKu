import type { FormEvent } from "react"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Loader2, Plus, ShieldCheck, Trash2, UserRound } from "lucide-react"

import { createUser, deleteUser, getUsers, updateUser } from "@/api/endpoints"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { TemplateSelect } from "@/components/ui/TemplateSelect"
import type { User, UserCreate, UserUpdate } from "@/types/media"

type UsersPageProps = {
  embedded?: boolean
}

const roleOptions = [
  { value: "user", label: "用户" },
  { value: "admin", label: "管理员" },
]

export function UsersPanel() {
  const queryClient = useQueryClient()
  const { data: users, isLoading } = useQuery({
    queryKey: ["users"],
    queryFn: getUsers,
  })

  const createMutation = useMutation({
    mutationFn: (data: UserCreate) => createUser(data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: UserUpdate }) => updateUser(id, data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => deleteUser(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  })

  const [showCreate, setShowCreate] = useState(false)
  const [newUsername, setNewUsername] = useState("")
  const [newPassword, setNewPassword] = useState("")
  const [newRole, setNewRole] = useState<"admin" | "user">("user")

  const handleCreate = (event: FormEvent) => {
    event.preventDefault()
    if (!newUsername.trim() || !newPassword.trim()) return
    createMutation.mutate({ username: newUsername.trim(), password: newPassword.trim(), role: newRole })
    setNewUsername("")
    setNewPassword("")
    setNewRole("user")
    setShowCreate(false)
  }

  const toggleActive = (user: User) => {
    updateMutation.mutate({ id: user.id, data: { is_active: !user.is_active } })
  }

  const toggleRole = (user: User) => {
    updateMutation.mutate({ id: user.id, data: { role: user.role === "admin" ? "user" : "admin" } })
  }

  return (
    <div className="admin-stack">
      <div className="settings-card">
        <div className="settings-card-header">
          <span>用户</span>
          <Button className="admin-primary-link" onClick={() => setShowCreate((value) => !value)}>
            <Plus className="h-4 w-4" />
            添加
          </Button>
        </div>

        {showCreate && (
          <form onSubmit={handleCreate} className="admin-form-grid user-form inline-create">
            <label>
              <span>用户名</span>
              <Input value={newUsername} onChange={(event) => setNewUsername(event.target.value)} placeholder="用户名" required />
            </label>
            <label>
              <span>密码</span>
              <Input value={newPassword} onChange={(event) => setNewPassword(event.target.value)} placeholder="密码" type="password" required />
            </label>
            <label>
              <span>角色</span>
              <TemplateSelect value={newRole} options={roleOptions} onValueChange={(value) => setNewRole(value as "admin" | "user")} ariaLabel="用户角色" />
            </label>
            <Button type="submit" className="admin-submit" disabled={createMutation.isPending}>
              {createMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
              创建
            </Button>
          </form>
        )}

        {isLoading ? (
          <div className="admin-loading">
            <Loader2 className="h-6 w-6 animate-spin" />
          </div>
        ) : (
          <div className="admin-resource-list">
            {users?.map((user) => (
              <div key={user.id} className="settings-row admin-user-row modern">
                <div className="admin-user-main">
                  <div className={`admin-user-avatar ${user.role === "admin" ? "admin" : ""}`}>{user.role === "admin" ? <ShieldCheck /> : <UserRound />}</div>
                  <div className="settings-row-left">
                    <span className="settings-row-label">{user.username}</span>
                    <span className="settings-row-desc">{new Date(user.created_at).toLocaleDateString()}</span>
                  </div>
                </div>
                <div className="settings-row-right admin-user-actions">
                  <button className={`admin-chip${user.role === "admin" ? " active" : ""}`} onClick={() => toggleRole(user)}>
                    {user.role === "admin" ? "管理员" : "用户"}
                  </button>
                  <button className={`admin-chip${user.is_active ? " success" : " danger"}`} onClick={() => toggleActive(user)}>
                    {user.is_active ? "启用" : "禁用"}
                  </button>
                  <button className="admin-icon-button danger" onClick={() => deleteMutation.mutate(user.id)} aria-label={`删除 ${user.username}`}>
                    <Trash2 />
                  </button>
                </div>
              </div>
            ))}
            {users?.length === 0 && <div className="admin-empty">暂无用户</div>}
          </div>
        )}
      </div>
    </div>
  )
}

export default function UsersPage({ embedded = false }: UsersPageProps) {
  if (embedded) return <UsersPanel />

  return (
    <section className="admin-page reveal">
      <div className="template-container admin-narrow">
        <UsersPanel />
      </div>
    </section>
  )
}
