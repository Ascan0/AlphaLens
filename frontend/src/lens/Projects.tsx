import { useEffect, useRef, useState } from 'react'
import {
  Archive,
  ChevronDown,
  ChevronRight,
  FileText,
  Folder,
  FolderPlus,
  MessageSquare,
  MoreHorizontal,
  Pin,
  Search,
  SquarePen,
  X,
} from 'lucide-react'
import { call, download } from './types'

type FolderInfo = {
  id: string
  name: string
  archived: boolean
  pinned: boolean
  files: number
}
type Thread = {
  sid: string
  project: string
  title: string
  label: string
  archived: boolean
  pinned: boolean
  created: string
  status: string
  count: number
}
type Note = {
  id: string
  name: string
  text: string
  revision: string
  updated: string
}
export const token = (f: Note) => f.id + ':' + f.revision
export const sessionKey = () => crypto.randomUUID().replace(/-/g, '')
export function useProjects() {
  const [projects, folders] = useState<FolderInfo[]>([])
  const [threads, list] = useState<Thread[]>([])
  const [ready, loaded] = useState(false)
  const [error, fail] = useState('')
  const [sid, select] = useState(
    () => sessionStorage.getItem('alpha-session') || sessionKey(),
  )
  const [pid, assign] = useState(
    () => sessionStorage.getItem('alpha-project') || '',
  )
  const [files, notes] = useState<Note[]>([])
  const [attached, attach] = useState<string[]>([])
  const [epoch, bump] = useState(0)
  const [open, drawer] = useState(false)
  const [view, inspect] = useState('')
  const [draft, memory] = useState('')
  const [exported, setExported] = useState<{
    name: string
    text: string
    pid: string
  }>()
  const [seed, prefill] = useState('')
  const refresh = () => bump((n) => n + 1)
  const current = threads.find((t) => t.sid === sid)
  const project = projects.find((p) => p.id === pid)
  const viewed = projects.find((p) => p.id === view)
  function choose(projectId = '', conversation = sessionKey()) {
    select(conversation)
    assign(projectId)
    attach([])
    if (projectId !== pid) notes([])
    memory('')
    prefill('')
    drawer(false)
  }
  useEffect(() => {
    sessionStorage.setItem('alpha-session', sid)
    sessionStorage.setItem('alpha-project', pid)
  }, [sid, pid])
  useEffect(() => {
    let live = true,
      timer = 0
    async function sync() {
      try {
        const [p, t] = await Promise.all([
          call<FolderInfo[]>('projects'),
          call<Thread[]>('sessions'),
        ])
        if (!live) return
        folders(p.sort((a, b) => Number(b.pinned) - Number(a.pinned)))
        list(t.sort((a, b) => Number(b.pinned) - Number(a.pinned)))
        loaded(true)
        if (
          t.some((x) => ['执行中', '正在暂停', '正在取消'].includes(x.status))
        )
          timer = window.setTimeout(sync, 2500)
      } catch (e) {
        if (live) fail((e as Error).message)
      }
    }
    void sync()
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [epoch])
  useEffect(() => {
    if (!ready) return
    if (
      current?.archived ||
      projects.some((p) => p.id === (current?.project ?? pid) && p.archived)
    )
      choose()
    else if (current && current.project !== pid) choose(current.project, sid)
    else if (pid && !project) choose()
  }, [ready, current, pid, project, projects, sid])
  useEffect(() => {
    let live = true
    if (pid && ready && project && !project.archived)
      call<Note[]>('projects/' + pid + '/files')
        .then((r) => {
          if (!live) return
          notes(r)
          attach((old) => old.filter((t) => r.some((x) => token(x) === t)))
        })
        .catch((e) => {
          if (live) fail(e.message)
        })
    return () => {
      live = false
    }
  }, [pid, sid, ready, project])
  return {
    projects,
    threads,
    ready,
    error,
    fail,
    sid,
    pid,
    files,
    attached,
    attach,
    open,
    drawer,
    view,
    exported,
    setExported,
    inspect,
    viewed,
    draft,
    memory,
    seed,
    prefill,
    refresh,
    current,
    project,
    choose,
    epoch,
  }
}
export type LibraryState = ReturnType<typeof useProjects>
type Actions = {
  lib: LibraryState
  chat: (pid?: string, sid?: string, file?: string) => void
  folder: (id: string) => void
}
function age(t: string) {
  const time = new Date(t)
  const min = (Date.now() - time.getTime()) / 60000
  return min < 1
    ? '刚刚'
    : min < 60
      ? Math.floor(min) + ' 分钟'
      : min < 1440
        ? Math.floor(min / 60) + ' 小时'
        : time.getMonth() + 1 + '/' + time.getDate()
}
export function Directory({ lib, chat, folder }: Actions) {
  const [query, search] = useState(''),
    [archived, archive] = useState(false)
  const [matches, match] = useState<string[]>([])
  const [fold, collapse] = useState<string[]>([])
  const [dialog, edit] = useState<{ thread?: Thread; project?: FolderInfo }>()
  const [name, title] = useState(''),
    [target, move] = useState(''),
    [error, fail] = useState(''),
    [busy, wait] = useState(false)
  const modal = useRef<HTMLDialogElement>(null)
  const q = query.trim().toLowerCase()
  useEffect(() => {
    if (!q) {
      match([])
      return
    }
    let live = true
    const t = window.setTimeout(
      () =>
        call<Thread[]>('sessions?q=' + encodeURIComponent(q))
          .then((r) => {
            if (live) match(r.map((x) => x.sid))
          })
          .catch((e) => {
            if (live) lib.fail(e.message)
          }),
      240,
    )
    return () => {
      live = false
      clearTimeout(t)
    }
  }, [q, lib.epoch])
  function form(thread?: Thread, project?: FolderInfo) {
    title(thread?.label ?? project?.name ?? '')
    move(thread?.project ?? '')
    edit({ thread, project })
    fail('')
    modal.current?.showModal()
  }
  async function save(action = 'save') {
    if (busy || !dialog) return
    const { thread: t, project: p } = dialog
    const removing = action === 'delete'
    if (
      removing &&
      !confirm(
        t
          ? '永久删除全部问答与任务记录？项目文件和已保存记忆会保留。'
          : '删除这个空项目？',
      )
    )
      return
    wait(true)
    fail('')
    try {
      const item = t || p
      const flags = {
        pinned: action === 'pin' ? !item?.pinned : !!item?.pinned,
        archived: action === 'archive' ? !item?.archived : !!item?.archived,
      }
      if (t) {
        const project = action === 'save' ? target : t.project
        if (
          project !== t.project &&
          !confirm(
            '移入新位置后会保留历史问答，原项目文件和记忆不会自动带入。继续移动？',
          )
        )
          return
        await call(
          'sessions/' + t.sid + (removing ? '/clear' : '/organize'),
          removing
            ? {}
            : { ...flags, title: action === 'save' ? name : t.title, project },
        )
        if (removing) sessionStorage.removeItem('alpha-prompt-' + t.sid)
        if (lib.sid === t.sid) {
          if (removing || flags.archived) chat()
          else if (project !== t.project) chat(project, t.sid)
        }
      } else {
        const result = await call<FolderInfo>(
          removing ? 'projects/' + p!.id + '/delete' : 'projects',
          removing
            ? {}
            : { ...flags, id: p?.id, name: action === 'save' ? name : p?.name },
        )
        if (removing || flags.archived) {
          if (lib.pid === p?.id || lib.view === p?.id) chat()
        } else if (!p || action === 'save') {
          archive(false)
          search('')
          folder(result.id)
        }
      }
      lib.refresh()
      modal.current?.close()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const items = lib.threads.filter(
    (t) =>
      archived === t.archived &&
      (!q || matches.includes(t.sid) || t.label.toLowerCase().includes(q)),
  )
  function row(t: Thread) {
    return (
      <div
        className={'dirLine threadLine' + (lib.sid === t.sid ? ' picked' : '')}
        key={t.sid}
      >
        <button
          title={
            t.label + ' · ' + t.created.replace('T', ' ') + ' · ' + t.status
          }
          onClick={() => (archived ? form(t) : chat(t.project, t.sid))}
        >
          {t.pinned ? <Pin /> : !t.project && <MessageSquare />}
          <span>{t.label}</span>
          <small>{t.status === '已完成' ? age(t.created) : t.status}</small>
        </button>
        <button aria-label={'管理对话 ' + t.label} onClick={() => form(t)}>
          <MoreHorizontal />
        </button>
      </div>
    )
  }
  const personal = items.filter((x) => !x.project)
  return (
    <div className="directory">
      <div className="dirSearch">
        <Search />
        <input
          aria-label="搜索项目和对话"
          placeholder="搜索项目和对话"
          value={query}
          onChange={(e) => search(e.target.value)}
        />
        {query && (
          <button aria-label="清除搜索" onClick={() => search('')}>
            <X />
          </button>
        )}
      </div>
      <div className="dirTitle">
        {archived ? '已归档' : '项目'}
        <button
          aria-label={archived ? '返回全部对话' : '查看归档'}
          title={archived ? '返回全部对话' : '查看归档'}
          aria-pressed={archived}
          onClick={() => archive(!archived)}
        >
          {archived ? <X /> : <Archive />}
        </button>
        {!archived && (
          <button aria-label="新建项目" title="新建项目" onClick={() => form()}>
            <FolderPlus />
          </button>
        )}
      </div>
      {lib.projects.map((p) => {
        const children = items.filter((x) => x.project === p.id)
        if (
          (archived ? !p.archived && !children.length : p.archived) ||
          (q && !p.name.toLowerCase().includes(q) && !children.length)
        )
          return null
        const closed = fold.includes(p.id) && !q
        return (
          <div key={p.id} className="dirGroup">
            <div
              className={
                'dirLine folderLine' + (p.id === lib.view ? ' picked' : '')
              }
            >
              <button
                aria-label={(closed ? '展开 ' : '折叠 ') + p.name}
                aria-expanded={!closed}
                onClick={() =>
                  collapse(
                    closed ? fold.filter((x) => x !== p.id) : [...fold, p.id],
                  )
                }
              >
                {closed ? <ChevronRight /> : <ChevronDown />}
              </button>
              <button
                onClick={() => (p.archived ? form(undefined, p) : folder(p.id))}
              >
                {p.pinned ? <Pin /> : <Folder />}
                <span>{p.name}</span>
              </button>
              {!archived && (
                <button
                  title="在项目中新建对话"
                  aria-label={'新对话 ' + p.name}
                  onClick={() => chat(p.id)}
                >
                  <SquarePen />
                </button>
              )}
              <button
                aria-label={'管理项目 ' + p.name}
                onClick={() => form(undefined, p)}
              >
                <MoreHorizontal />
              </button>
            </div>
            {!closed && !p.archived && children.map(row)}
          </div>
        )
      })}
      {!archived && !lib.projects.some((p) => !p.archived) && !q && (
        <button className="dirEmpty" onClick={() => form()}>
          ＋ 创建研究项目
        </button>
      )}
      <div className="dirTitle">{archived ? '已归档对话' : '独立对话'}</div>
      {personal.map(row)}
      {!personal.length && (
        <p className="muted">{q ? '没有匹配的独立对话' : '暂无对话'}</p>
      )}
      <dialog ref={modal} className="organize" onClose={() => edit(undefined)}>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            void save()
          }}
        >
          <div className="spread">
            <h2>
              {dialog?.thread
                ? '管理对话'
                : dialog?.project
                  ? '管理项目'
                  : '新建项目'}
            </h2>
            <button
              type="button"
              aria-label="关闭管理"
              onClick={() => modal.current?.close()}
            >
              <X />
            </button>
          </div>
          <label>
            {dialog?.thread ? '对话标题' : '项目名称'}
            <input
              autoFocus
              required
              maxLength={dialog?.thread ? 80 : 50}
              value={name}
              placeholder={
                dialog?.thread ? '为对话命名' : '例如，低波动策略研究'
              }
              onChange={(e) => title(e.target.value)}
            />
          </label>
          {dialog?.thread && (
            <label>
              所属项目
              <select value={target} onChange={(e) => move(e.target.value)}>
                <option value="">独立对话</option>
                {lib.projects
                  .filter((x) => !x.archived)
                  .map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {(dialog?.thread || dialog?.project) && (
            <div className="row">
              <button disabled={busy} type="button" onClick={() => save('pin')}>
                {(dialog?.thread ?? dialog?.project)?.pinned
                  ? '取消置顶'
                  : '置顶'}
              </button>
              <button
                disabled={busy}
                type="button"
                onClick={() => save('archive')}
              >
                {(dialog?.thread ?? dialog?.project)?.archived
                  ? '恢复'
                  : '归档'}
              </button>
              <button
                disabled={busy}
                type="button"
                className="danger"
                onClick={() => save('delete')}
              >
                删除
              </button>
            </div>
          )}
          {error && (
            <p className="warning" role="alert">
              {error}
            </p>
          )}
          <button className="primary" disabled={busy || !name.trim()}>
            {dialog?.thread || dialog?.project ? '保存更改' : '创建项目'}
          </button>
        </form>
      </dialog>
    </div>
  )
}

export function ProjectPage({
  lib,
  chat,
  manage,
}: Omit<Actions, 'folder'> & { manage: () => void }) {
  const project = lib.viewed
  const pid = lib.view
  const base = 'projects/' + pid + '/files'
  const [files, list] = useState<Note[]>([])
  const [file, edit] = useState<Partial<Note> | undefined>(() =>
    lib.exported?.pid === pid ? lib.exported : undefined,
  )
  useEffect(() => {
    lib.setExported(undefined)
  }, [])
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const upload = useRef<HTMLInputElement>(null)
  useEffect(() => {
    let live = true
    if (project && !project.archived)
      call<Note[]>(base)
        .then((r) => {
          if (live) list(r)
        })
        .catch((e) => {
          if (live) fail(e.message)
        })
    return () => {
      live = false
    }
  }, [base, project])
  if (!project || project.archived)
    return <p className="muted">正在更新项目…</p>
  const threads = lib.threads.filter((t) => t.project === pid && !t.archived)
  async function save(remove = false) {
    if (
      !file ||
      busy ||
      (remove && !confirm('删除本地文件？已生成的历史问答会保留。'))
    )
      return
    wait(true)
    fail('')
    try {
      const { name, text, id, revision } = file
      await call(
        remove ? base + '/' + id + '/' + revision + '/delete' : base,
        remove ? {} : { name, text, id, revision },
      )
      edit(undefined)
      lib.refresh()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function read(f?: File) {
    if (!f) return
    try {
      if (f.size > 48000) throw Error('文件过大，请选择不超过 12000 字的文本。')
      const text = new TextDecoder('utf-8', { fatal: true }).decode(
        await f.arrayBuffer(),
      )
      if (text.length > 12000) throw Error('文件超过 12000 字，请拆分后导入。')
      edit({ name: f.name, text })
      fail('')
    } catch (e) {
      fail(
        e instanceof TypeError ? '请使用 UTF-8 文本文件' : (e as Error).message,
      )
    }
  }
  return (
    <section className="projectView">
      {lib.pid === pid && (
        <button className="plain" onClick={() => chat(pid, lib.sid)}>
          ← 返回当前对话
        </button>
      )}
      <div className="spread">
        <h1>
          <Folder />
          {project.name}
        </h1>
        <div className="row">
          <button onClick={manage}>项目记忆</button>
          <button className="primary" onClick={() => chat(pid)}>
            <SquarePen />
            新对话
          </button>
        </div>
      </div>
      <section className="box">
        <div className="spread">
          <h2>项目文件 · {files.length}</h2>
          <div className="row">
            <input
              ref={upload}
              hidden
              type="file"
              accept=".txt,.md,.json,.csv"
              onChange={(e) => {
                void read(e.target.files?.[0])
                e.target.value = ''
              }}
            />
            <button
              disabled={!!file}
              onClick={() => edit({ name: '研究笔记.md', text: '' })}
            >
              新建笔记
            </button>
            <button disabled={!!file} onClick={() => upload.current?.click()}>
              导入文件
            </button>
          </div>
        </div>
        <p className="muted">
          本机保存 UTF-8 文本，支持 TXT、MD、CSV、JSON，每份最多 12,000
          字。只有明确引用的文件才会发送给所选模型。
        </p>
        {error && (
          <p className="warning" role="alert">
            {error}
          </p>
        )}
        {file ? (
          <div className="fileEdit">
            <input
              aria-label="文件名"
              maxLength={100}
              value={file.name}
              onChange={(e) => edit({ ...file, name: e.target.value })}
            />
            <textarea
              aria-label="文件内容"
              value={file.text}
              maxLength={12000}
              onChange={(e) => edit({ ...file, text: e.target.value })}
            />
            <div className="row">
              <button
                className="primary"
                disabled={busy || !file.name?.trim() || !file.text?.trim()}
                onClick={() => save()}
              >
                保存文件
              </button>
              <button
                onClick={() => {
                  edit(undefined)
                  fail('')
                }}
              >
                取消
              </button>
              {file.id && (
                <button
                  disabled={busy}
                  className="danger"
                  onClick={() => save(true)}
                >
                  删除文件
                </button>
              )}
            </div>
          </div>
        ) : (
          files.map((f) => (
            <div key={f.id} className="projectRow">
              <button className="plain" onClick={() => edit(f)}>
                <FileText />
                {f.name}
              </button>
              <span className="muted">
                {f.text.length} 字 · {f.updated.replace('T', ' ')}
              </span>
              <div className="row">
                <button onClick={() => download(f.text, f.name)}>导出</button>
                <button onClick={() => chat(pid, undefined, token(f))}>
                  引用到新对话
                </button>
              </div>
            </div>
          ))
        )}
      </section>
      <section className="box">
        <h2>项目对话 · {threads.length}</h2>
        {!threads.length && (
          <p className="muted">
            在这里新建对话，或从侧栏的对话菜单移入已有记录。
          </p>
        )}
        {threads.map((t) => (
          <div key={t.sid} className="projectRow">
            <button className="plain" onClick={() => chat(pid, t.sid)}>
              <MessageSquare />
              {t.label}
            </button>
            <span className="muted">
              {t.count} 轮 · {t.status} · {t.created.replace('T', ' ')}
            </span>
          </div>
        ))}
      </section>
    </section>
  )
}
