// Owns workspace navigation, branding, run selection and model/theme indicators.
import { forwardRef, useId, useImperativeHandle, useRef, useState } from 'react'
import { Check, ChevronsUpDown, GitCompareArrows, PanelLeftClose, PanelLeftOpen, Receipt } from 'lucide-react'
import { DropdownMenu } from 'radix-ui'
import type { LucideIcon } from 'lucide-react'
import { AnimatePresence, LayoutGroup, motion, useAnimate } from 'motion/react'
import LayoutDashboardIcon from '../components/icons/layout-dashboard-icon.tsx'
import PlugConnectedIcon from '../components/icons/plug-connected-icon.tsx'
import FileDescriptionIcon from '../components/icons/file-description-icon.tsx'
import ClockIcon from '../components/icons/clock-icon.tsx'
import TriangleAlertIcon from '../components/icons/triangle-alert-icon.tsx'
import HistoryCircleIcon from '../components/icons/history-circle-icon.tsx'
import MoonIcon from '../components/icons/moon-icon.tsx'
import BrightnessDownIcon from '../components/icons/brightness-down-icon.tsx'
import type { AnimatedIconHandle, AnimatedIconProps } from '../components/icons/types.ts'
import { ease, fast, quick } from '../lib/motion.ts'
import { Loading, ErrorState } from '../components/states.tsx'
import { Button } from '../components/ui/button.tsx'
import { Tooltip } from '../components/ui/tooltip.tsx'
import { modelLabel, openItems, projectName, runLabel, updatedWords } from '../domain/derive.ts'
import type { Config, RunData, SavedRun } from '../domain/types.ts'
import type { Resource } from '../state/use-resource.ts'
import { href, screens, screenNames } from '../state/router.ts'
import type { Screen } from '../state/router.ts'
import { cn } from '../lib/utils.ts'
export function Brand({ compact = false }: { compact?: boolean }) {
  return <span className="inline-flex items-center gap-2 text-sm font-semibold tracking-tight">
    <span className="grid size-6 place-items-center rounded-md bg-primary text-primary-foreground">
    <svg className="size-4" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <rect x="1.5" y="3" width="10" height="14" rx="5" transform="rotate(-25 6.5 10)" />
      <rect x="8.5" y="3" width="10" height="14" rx="5" transform="rotate(25 13.5 10)" />
    </svg>
    </span>
    <span className={cn(compact && 'sr-only')}>Interlock</span>
  </span>
}

/** Collapses the desktop sidebar to an icon rail and back (also Ctrl/Cmd+B). */
export function SidebarToggle({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const label = collapsed ? 'Expand sidebar' : 'Collapse sidebar'
  const Icon = collapsed ? PanelLeftOpen : PanelLeftClose
  return <Tooltip content={<>{label} <kbd className="ml-1 text-muted-foreground">Ctrl B</kbd></>} side={collapsed ? 'right' : 'bottom'}>
    <Button variant="ghost" size="icon" className="size-8" onClick={onToggle} aria-label={label} aria-expanded={!collapsed}>
      <Icon strokeWidth={1.75} aria-hidden="true" />
    </Button>
  </Tooltip>
}

/** Lucide glyphs itshover has no match for get the same start/stop handle: a small nudge on hover. */
function nudging(Icon: LucideIcon) {
  return forwardRef<AnimatedIconHandle, AnimatedIconProps>(function Nudge({ size, strokeWidth, className }, ref) {
    const [scope, animate] = useAnimate()
    useImperativeHandle(ref, () => ({
      startAnimation: () => { animate(scope.current, { x: [0, 2, 0] }, { duration: fast, ease }) },
      stopAnimation: () => { animate(scope.current, { x: 0 }, { duration: quick, ease }) },
    }))
    return <motion.span ref={scope} className="inline-flex"><Icon size={size} strokeWidth={strokeWidth} className={className} /></motion.span>
  })
}

// itshover animated icons; each plays when its whole row is hovered, not just the glyph.
const icons = {
  overview: LayoutDashboardIcon, interfaces: PlugConnectedIcon, compliance: FileDescriptionIcon, changes: nudging(GitCompareArrows),
  bids: nudging(Receipt), schedule: ClockIcon, needs: TriangleAlertIcon, runs: HistoryCircleIcon,
}

/** Starts and stops an animated icon from its parent's hover. */
function useIconHover() {
  const ref = useRef<AnimatedIconHandle>(null)
  return { ref, onMouseEnter: () => ref.current?.startAnimation(), onMouseLeave: () => ref.current?.stopAnimation() }
}

export function WorkspaceNav({ run, screen, runId, collapsed = false, onClose }: {
  run?: RunData | null
  screen?: Screen
  runId: string
  collapsed?: boolean
  onClose: () => void
}) {
  const count = run ? openItems(run).length : 0
  // The nav renders in the sidebar and the phone sheet at once; a group id per instance keeps each pill local.
  return <LayoutGroup id={useId()}><nav aria-label="Workspace" className="grid gap-0.5">
    {screens.map(item => <NavItem key={item} item={item} active={screen === item} href={href(runId, item)} count={count} collapsed={collapsed} onClose={onClose} />)}
  </nav></LayoutGroup>
}

function NavItem({ item, active, href, count, collapsed, onClose }: { item: Screen; active: boolean; href: string; count: number; collapsed: boolean; onClose: () => void }) {
  const Icon = icons[item]
  const { ref, ...hover } = useIconHover()
  const link = <a
    href={href}
    onClick={onClose}
    {...hover}
    aria-current={active ? 'page' : undefined}
    className={cn(
      'group relative isolate flex h-8 items-center gap-2.5 rounded-md text-sm text-foreground/75 transition-colors hover:bg-foreground/5 hover:text-foreground max-[1100px]:h-11',
      collapsed ? 'justify-center' : 'px-2',
      active && 'font-medium text-foreground hover:bg-transparent',
    )}
  >
    {/* One pill shared by every item: it glides to the active screen. */}
    {active && <motion.span layoutId="nav-active" aria-hidden="true" transition={{ duration: fast, ease }}
      className="absolute inset-0 -z-10 rounded-md bg-card shadow-card ring-1 ring-border" />}
    <Icon ref={ref} size={16} className={cn('shrink-0', active ? 'text-foreground' : 'text-muted-foreground group-hover:text-foreground')} strokeWidth={1.75} aria-hidden="true" />
    <span className={cn(collapsed && 'sr-only')}>{screenNames[item]}</span>
    {/* Rail: the count shrinks to a dot on the icon; the number stays in the accessible name. */}
    {item === 'needs' && count > 0 && (collapsed
      ? <span data-open-count className="absolute top-1 right-1.5 size-2 rounded-full bg-pill-warning-ink ring-2 ring-background"><span className="sr-only">, {count} open</span></span>
      : <span data-open-count className="ml-auto grid h-5 min-w-5 place-items-center rounded-full bg-pill-warning px-1.5 text-[11px] font-medium text-pill-warning-ink">{count}</span>)}
  </a>
  return collapsed ? <Tooltip content={item === 'needs' && count ? `${screenNames[item]} · ${count} open` : screenNames[item]} side="right">{link}</Tooltip> : link
}

export function ThemeToggle({ theme, onToggle }: { theme: string; onToggle: () => void }) {
  const Icon = theme === 'light' ? MoonIcon : BrightnessDownIcon
  const next = theme === 'light' ? 'dark' : 'light'
  const { ref, ...hover } = useIconHover()
  return <Tooltip content={`Switch to ${next} theme`}>
    <Button variant="ghost" size="icon" className="size-8 max-[1100px]:size-11" onClick={onToggle} {...hover} aria-label={`Switch to ${next} theme`}>
      {/* Icon swap: same 150ms both ways, a quarter turn and a fade. */}
      <AnimatePresence mode="popLayout" initial={false}>
        <motion.span key={theme} className="inline-flex" aria-hidden="true"
          initial={{ opacity: 0, rotate: -90 }} animate={{ opacity: 1, rotate: 0 }} exit={{ opacity: 0, rotate: 90 }} transition={{ duration: quick, ease }}>
          <Icon ref={ref} size={16} strokeWidth={1.75} />
        </motion.span>
      </AnimatePresence>
    </Button>
  </Tooltip>
}

export function RunSwitcher({ resource, selected, created, collapsed = false, onClose }: {
  resource: Resource<SavedRun[]>
  selected?: string
  created: { id: string; project: string } | null
  collapsed?: boolean
  onClose: () => void
}) {
  const [open, setOpen] = useState(false)
  if (!resource.result) return <Loading rows={1} />
  if (!resource.result.data) return <ErrorState error={resource.result.error} onRetry={resource.retry} />
  if (!resource.result.data.length && !created) return <p className="text-xs text-muted-foreground">No saved runs.</p>
  const runs: SavedRun[] = created && !resource.result.data.some(run => run.id === created.id)
    ? [{ id: created.id, project: created.project } as SavedRun, ...resource.result.data] : resource.result.data
  const row = runs.find(run => run.id === selected)
  const name = row ? projectName(row) : 'Choose a run'
  const title = row?.updated ? runLabel(row) : row ? name : undefined
  const choose = (id: string) => { window.location.hash = href(id, 'overview'); onClose() }
  return <DropdownMenu.Root open={open} onOpenChange={setOpen}>
    {/* Two lines: the project name, then when the run was saved. The full label rides in `title` and sr-only text. */}
    <DropdownMenu.Trigger title={title} className={cn(
      'group flex w-full min-w-0 items-center gap-2.5 rounded-lg border border-border bg-card px-2 py-1.5 text-left shadow-card transition-[border-color,background-color] hover:border-input data-[state=open]:border-input data-[state=open]:bg-raised',
      collapsed && 'justify-center border-transparent bg-transparent p-0 shadow-none hover:border-transparent data-[state=open]:border-transparent data-[state=open]:bg-transparent',
    )}>
      <span aria-hidden="true" className="grid size-7 shrink-0 place-items-center rounded-md bg-primary text-xs font-semibold text-primary-foreground">{name.charAt(0).toUpperCase()}</span>
      <span aria-hidden="true" className={cn('grid min-w-0 flex-1 leading-tight', collapsed && 'hidden')}>
        <span className="truncate text-[13px] font-medium">{name}</span>
        {row?.updated && <span className="truncate text-xs text-muted-foreground">{updatedWords(row.updated)}</span>}
      </span>
      <span className="sr-only">{title ?? name}</span>
      <ChevronsUpDown aria-hidden="true" className={cn('size-4 shrink-0 text-muted-foreground transition-colors group-hover:text-foreground', collapsed && 'hidden')} />
    </DropdownMenu.Trigger>
    <AnimatePresence>{open && <DropdownMenu.Portal forceMount>
      <DropdownMenu.Content forceMount asChild align="start" side={collapsed ? 'right' : 'bottom'} sideOffset={6} collisionPadding={12}>
        <motion.div
          className="z-50 grid max-h-(--radix-dropdown-menu-content-available-height) min-w-(--radix-dropdown-menu-trigger-width) origin-(--radix-dropdown-menu-content-transform-origin) gap-0.5 overflow-y-auto rounded-lg border bg-popover p-1 text-popover-foreground shadow-pop"
          initial={{ opacity: 0, scale: 0.97 }}
          animate={{ opacity: 1, scale: 1, transition: { duration: fast, ease } }}
          exit={{ opacity: 0, scale: 0.97, transition: { duration: quick, ease } }}
        >
          <DropdownMenu.Label className="px-2 pt-1.5 pb-1 text-[11px] font-medium text-muted-foreground">Runs</DropdownMenu.Label>
          <DropdownMenu.RadioGroup value={selected ?? ''} onValueChange={choose}>
            {runs.map(run => <DropdownMenu.RadioItem key={run.id} value={run.id} title={runLabel(run)}
              className="grid cursor-pointer grid-cols-[16px_minmax(0,1fr)] items-center gap-x-2 rounded-md px-2 py-1.5 outline-none select-none data-highlighted:bg-accent">
              <DropdownMenu.ItemIndicator className="row-span-2"><Check className="size-4" aria-hidden="true" /></DropdownMenu.ItemIndicator>
              <span className="col-start-2 truncate text-[13px] font-medium">{projectName(run)}</span>
              <span className="col-start-2 flex items-center gap-2 text-xs text-muted-foreground">
                {run.updated && <span className="truncate">{updatedWords(run.updated)}</span>}
                {run.running && <span className="inline-flex items-center gap-1 text-foreground"><span aria-hidden="true" className="size-1.5 rounded-full bg-positive" />running</span>}
              </span>
            </DropdownMenu.RadioItem>)}
          </DropdownMenu.RadioGroup>
        </motion.div>
      </DropdownMenu.Content>
    </DropdownMenu.Portal>}</AnimatePresence>
  </DropdownMenu.Root>
}

/** Model status as a dot and a short label: grey while checking or replaying, green when a key is set. */
export function ModelLine({ resource, collapsed = false }: { resource: Resource<Config>; collapsed?: boolean }) {
  const status = (label: string, live = false) => <p className="flex min-w-0 items-center gap-2">
    <span aria-hidden="true" className={cn('size-1.5 shrink-0 rounded-full', live ? 'bg-positive' : 'bg-faint')} />
    <span className={cn('truncate', collapsed && 'sr-only')} title={label}>{label}</span>
  </p>
  if (!resource.result) return status('Checking model…')
  const config = resource.result.data
  if (!config) return collapsed ? status('Replay · no model') : <div className="grid gap-1">
    {status('Replay · no model')}
    <Button variant="link" size="sm" className="justify-self-start" onClick={resource.retry}>Retry configuration</Button>
  </div>
  return status(modelLabel(config), !config.offline && config.key_set)
}
