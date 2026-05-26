"use client"

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { CSSProperties, MouseEvent as ReactMouseEvent, PointerEvent as ReactPointerEvent } from "react"

type GlideCarouselOptions = {
  itemSelector: string
  fallbackStep: number
}

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value))
}

function prefersReducedMotion() {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches
}

export function useGlideCarousel({ itemSelector, fallbackStep }: GlideCarouselOptions) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const trackRef = useRef<HTMLDivElement>(null)
  const frameRef = useRef<number | null>(null)
  const offsetRef = useRef(0)
  const targetRef = useRef(0)
  const maxOffsetRef = useRef(0)
  const velocityRef = useRef(0)
  const dragRef = useRef({
    active: false,
    pointerId: -1,
    startX: 0,
    startOffset: 0,
    lastX: 0,
    lastTime: 0,
    moved: false,
    captured: false,
  })

  const [offset, setOffsetState] = useState(0)
  const [scrollState, setScrollState] = useState({ canPrev: false, canNext: false })
  const [isDragging, setIsDragging] = useState(false)

  const setOffset = useCallback((value: number) => {
    const next = clamp(value, 0, maxOffsetRef.current)
    offsetRef.current = next
    setOffsetState((current) => (Math.abs(current - next) < 0.01 ? current : next))
    const nextScrollState = {
      canPrev: next > 2,
      canNext: next < maxOffsetRef.current - 2,
    }
    setScrollState((current) => (
      current.canPrev === nextScrollState.canPrev && current.canNext === nextScrollState.canNext
        ? current
        : nextScrollState
    ))
  }, [])

  const measure = useCallback(() => {
    const track = trackRef.current
    const viewport = viewportRef.current
    if (!track || !viewport) {
      maxOffsetRef.current = 0
      setScrollState({ canPrev: false, canNext: false })
      return
    }

    maxOffsetRef.current = Math.max(0, track.scrollWidth - viewport.clientWidth)
    setOffset(offsetRef.current)
  }, [setOffset])

  const getStep = useCallback(() => {
    const track = trackRef.current
    if (!track) return fallbackStep
    const firstItem = track.querySelector<HTMLElement>(itemSelector)
    const gap = Number.parseFloat(window.getComputedStyle(track).columnGap || "0")
    return firstItem ? firstItem.offsetWidth + gap : fallbackStep
  }, [fallbackStep, itemSelector])

  const stopAnimation = useCallback(() => {
    if (frameRef.current) {
      window.cancelAnimationFrame(frameRef.current)
      frameRef.current = null
    }
  }, [])

  const animateTo = useCallback((target: number, initialVelocity = 0) => {
    stopAnimation()

    const finalTarget = clamp(target, 0, maxOffsetRef.current)
    targetRef.current = finalTarget

    if (prefersReducedMotion()) {
      setOffset(finalTarget)
      return
    }

    velocityRef.current = initialVelocity
    let lastTime = performance.now()

    const tick = (now: number) => {
      const dt = clamp((now - lastTime) / 16.667, 0.5, 2)
      lastTime = now

      const current = offsetRef.current
      const distance = targetRef.current - current
      velocityRef.current += distance * 0.055 * dt
      velocityRef.current *= Math.pow(0.78, dt)

      const next = current + velocityRef.current * dt
      setOffset(next)

      if (Math.abs(distance) < 0.35 && Math.abs(velocityRef.current) < 0.35) {
        setOffset(targetRef.current)
        frameRef.current = null
        return
      }

      frameRef.current = window.requestAnimationFrame(tick)
    }

    frameRef.current = window.requestAnimationFrame(tick)
  }, [setOffset, stopAnimation])

  const slide = useCallback((direction: -1 | 1) => {
    measure()
    animateTo(offsetRef.current + direction * getStep())
  }, [animateTo, getStep, measure])

  const scrollToIndex = useCallback((index: number) => {
    measure()
    animateTo(Math.max(0, index) * getStep())
  }, [animateTo, getStep, measure])

  const snapToNearest = useCallback((momentum = 0) => {
    const step = getStep()
    const projected = clamp(offsetRef.current + momentum * 7, 0, maxOffsetRef.current)
    animateTo(Math.round(projected / step) * step, momentum)
  }, [animateTo, getStep])

  const reset = useCallback(() => {
    animateTo(0)
  }, [animateTo])

  const onPointerDown = useCallback((event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.pointerType === "mouse" && event.button !== 0) return

    if ((event.target as HTMLElement | null)?.closest("img")) {
      event.preventDefault()
    }

    measure()
    stopAnimation()

    dragRef.current = {
      active: true,
      pointerId: event.pointerId,
      startX: event.clientX,
      startOffset: offsetRef.current,
      lastX: event.clientX,
      lastTime: performance.now(),
      moved: false,
      captured: false,
    }
    velocityRef.current = 0
  }, [measure, stopAnimation])

  const onPointerMove = useCallback((event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    if (!drag.active || drag.pointerId !== event.pointerId) return

    const now = performance.now()
    const next = clamp(drag.startOffset + drag.startX - event.clientX, 0, maxOffsetRef.current)
    const dt = Math.max(1, now - drag.lastTime)

    if (Math.abs(event.clientX - drag.startX) > 5) {
      drag.moved = true
      if (!drag.captured) {
        drag.captured = true
        setIsDragging(true)
        event.currentTarget.setPointerCapture(event.pointerId)
      }
      event.preventDefault()
    }

    if (!drag.moved) return

    velocityRef.current = ((next - offsetRef.current) / dt) * 16.667
    drag.lastX = event.clientX
    drag.lastTime = now
    setOffset(next)
  }, [setOffset])

  const endDrag = useCallback((event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    if (!drag.active || drag.pointerId !== event.pointerId) return

    drag.active = false
    setIsDragging(false)

    if (drag.captured) {
      try {
        event.currentTarget.releasePointerCapture(event.pointerId)
      } catch {
        // Pointer capture may already be released by the browser.
      }
    }

    if (drag.moved) {
      snapToNearest(velocityRef.current)
    }
  }, [snapToNearest])

  const onClickCapture = useCallback((event: ReactMouseEvent<HTMLDivElement>) => {
    if (!dragRef.current.moved) return
    event.preventDefault()
    event.stopPropagation()
    dragRef.current.moved = false
  }, [])

  useEffect(() => {
    measure()
    const raf = window.requestAnimationFrame(() => {
      measure()
      window.requestAnimationFrame(measure)
    })
    const track = trackRef.current
    const viewport = viewportRef.current
    if (!track || !viewport || typeof ResizeObserver === "undefined") {
      return () => window.cancelAnimationFrame(raf)
    }

    const observer = new ResizeObserver(measure)
    observer.observe(track)
    observer.observe(viewport)
    window.addEventListener("resize", measure)

    return () => {
      window.cancelAnimationFrame(raf)
      observer.disconnect()
      window.removeEventListener("resize", measure)
    }
  }, [measure])

  useEffect(() => stopAnimation, [stopAnimation])

  const trackStyle = useMemo<CSSProperties>(() => ({
    transform: `translate3d(${-offset}px, 0, 0)`,
  }), [offset])

  const viewportHandlers = useMemo(() => ({
    onPointerDown,
    onPointerMove,
    onPointerUp: endDrag,
    onPointerCancel: endDrag,
    onClickCapture,
  }), [endDrag, onClickCapture, onPointerDown, onPointerMove])

  return {
    viewportRef,
    trackRef,
    trackStyle,
    viewportHandlers,
    isDragging,
    scrollState,
    slide,
    scrollToIndex,
    measure,
    reset,
  }
}
