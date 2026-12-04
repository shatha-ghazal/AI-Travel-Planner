import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent } from 'react'
import { useLocation } from 'react-router'
import { Brand } from './Brand'
import { SignedInNavigation } from './SignedInNavigation'

export function MobileDrawer() {
  const dialog = useRef<HTMLDialogElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const { pathname } = useLocation()

  function show() {
    dialog.current?.showModal()
    setOpen(true)
    closeButton.current?.focus()
  }

  function dismiss() {
    dialog.current?.close()
    setOpen(false)
  }

  useEffect(() => {
    dialog.current?.close()
    setOpen(false)
  }, [pathname])

  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 48rem)')
    function closeOnDesktop(event: MediaQueryListEvent) {
      if (event.matches && dialog.current?.open) {
        dialog.current.close()
        setOpen(false)
        document.getElementById('page-title')?.focus({ preventScroll: true })
      }
    }

    desktop.addEventListener('change', closeOnDesktop)
    return () => desktop.removeEventListener('change', closeOnDesktop)
  }, [])

  function keepTabInDrawer(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key !== 'Tab') return

    const controls = event.currentTarget.querySelectorAll<HTMLElement>('button, a[href]')
    const first = controls[0]
    const last = controls[controls.length - 1]
    const boundary = event.shiftKey ? first : last

    if (document.activeElement === boundary) {
      event.preventDefault()
      const next = event.shiftKey ? last : first
      next.focus()
    }
  }

  function closeOnNavigation(event: MouseEvent<HTMLAnchorElement>) {
    if (!(event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) && event.button === 0) dismiss()
  }

  return (
    <>
      <header className="mobile-header">
        <Brand />
        <button type="button" className="button button-outline" aria-expanded={open}
          aria-haspopup="dialog" aria-controls="mobile-navigation" onClick={show}>
          Menu
        </button>
      </header>
      <dialog ref={dialog} id="mobile-navigation" className="mobile-drawer" aria-labelledby="drawer-title"
        onKeyDown={keepTabInDrawer}
        onCancel={(event) => { event.preventDefault(); dismiss() }}
        onClick={(event) => { if (event.target === event.currentTarget) dismiss() }}>
        <div className="drawer-content">
          <div className="drawer-header">
            <h2 id="drawer-title">Navigation</h2>
            <button type="button" className="button button-outline" ref={closeButton} onClick={dismiss}>Close</button>
          </div>
          <SignedInNavigation onNavigate={closeOnNavigation} />
        </div>
      </dialog>
    </>
  )
}
