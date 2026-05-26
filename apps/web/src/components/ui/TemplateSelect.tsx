"use client"

import { useEffect, useId, useMemo, useRef, useState } from "react"
import { Check, ChevronDown } from "lucide-react"

import { cn } from "@/lib/utils"

export type TemplateSelectOption = {
  value: string
  label: string
  disabled?: boolean
}

type TemplateSelectProps = {
  value: string
  options: TemplateSelectOption[]
  onValueChange: (value: string) => void
  disabled?: boolean
  placeholder?: string
  className?: string
  ariaLabel?: string
}

export function TemplateSelect({
  value,
  options,
  onValueChange,
  disabled = false,
  placeholder = "请选择",
  className,
  ariaLabel,
}: TemplateSelectProps) {
  const id = useId()
  const wrapRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const selected = useMemo(() => options.find((option) => option.value === value), [options, value])

  useEffect(() => {
    if (!open) return

    const onPointerDown = (event: PointerEvent) => {
      if (!wrapRef.current?.contains(event.target as Node)) setOpen(false)
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false)
        buttonRef.current?.focus()
      }
    }

    document.addEventListener("pointerdown", onPointerDown)
    document.addEventListener("keydown", onKeyDown)
    return () => {
      document.removeEventListener("pointerdown", onPointerDown)
      document.removeEventListener("keydown", onKeyDown)
    }
  }, [open])

  const enabledOptions = options.filter((option) => !option.disabled)

  const moveSelection = (direction: 1 | -1) => {
    if (enabledOptions.length === 0) return
    const currentIndex = Math.max(0, enabledOptions.findIndex((option) => option.value === value))
    const next = enabledOptions[(currentIndex + direction + enabledOptions.length) % enabledOptions.length]
    onValueChange(next.value)
  }

  return (
    <div ref={wrapRef} className={cn("template-select", className)}>
      <button
        ref={buttonRef}
        type="button"
        className="template-select-trigger"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={`${id}-listbox`}
        disabled={disabled}
        onClick={() => setOpen((current) => !current)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown") {
            event.preventDefault()
            if (!open) setOpen(true)
            else moveSelection(1)
          }
          if (event.key === "ArrowUp") {
            event.preventDefault()
            if (!open) setOpen(true)
            else moveSelection(-1)
          }
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault()
            setOpen((current) => !current)
          }
        }}
      >
        <span>{selected?.label || placeholder}</span>
        <ChevronDown className={cn("template-select-chevron", open && "open")} />
      </button>

      {open && !disabled && (
        <div id={`${id}-listbox`} className="template-select-menu" role="listbox">
          {options.map((option) => {
            const active = option.value === value
            return (
              <button
                key={option.value}
                type="button"
                role="option"
                aria-selected={active}
                className={cn("template-select-option", active && "active")}
                disabled={option.disabled}
                onClick={() => {
                  if (option.disabled) return
                  onValueChange(option.value)
                  setOpen(false)
                  buttonRef.current?.focus()
                }}
              >
                <Check className={cn("template-select-check", active && "active")} />
                <span>{option.label}</span>
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}
