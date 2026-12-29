import { memo, useEffect, useMemo, useRef, useState } from 'react'
import './RollingNumber.css'

const DIGIT_STRIP = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9]

function usePrefersReducedMotion() {
  const [reduced, setReduced] = useState(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  })

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    const onChange = (e) => setReduced(e.matches)
    if (mq.addEventListener) {
      mq.addEventListener('change', onChange)
      return () => mq.removeEventListener('change', onChange)
    }
    mq.addListener(onChange)
    return () => mq.removeListener(onChange)
  }, [])

  return reduced
}

export const RollingDigit = memo(function RollingDigit({
  digit,
  duration = 1200,
  isInitial = false,
  reducedMotion = false,
}) {
  const trackRef = useRef(null)
  const currentIdxRef = useRef(isInitial ? 0 : digit)
  const rafRef = useRef(null)
  const hasMountedRef = useRef(false)

  useEffect(() => {
    const el = trackRef.current
    if (!el) return

    if (rafRef.current) {
      cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }

    if (reducedMotion) {
      currentIdxRef.current = digit
      el.classList.remove('is-rolling')
      el.style.transform = `translate3d(0, -${digit * 1.2}em, 0)`
      hasMountedRef.current = true
      return
    }

    const fromIdx = !hasMountedRef.current ? 0 : currentIdxRef.current % 10
    hasMountedRef.current = true

    // Determine upward target index on the 20-digit strip
    let toIdx
    if (fromIdx === digit) {
      if (isInitial && digit > 0) {
        toIdx = 10 + digit
      } else {
        currentIdxRef.current = digit
        el.classList.remove('is-rolling')
        el.style.transform = `translate3d(0, -${digit * 1.2}em, 0)`
        return
      }
    } else if (digit > fromIdx) {
      toIdx = isInitial ? 10 + digit : digit
    } else {
      toIdx = 10 + digit
    }

    el.classList.add('is-rolling')
    el.style.transform = `translate3d(0, -${fromIdx * 1.2}em, 0)`

    const startTime = performance.now()
    const step = (now) => {
      const elapsed = now - startTime
      const t = duration > 0 ? Math.min(Math.max(elapsed / duration, 0), 1) : 1
      // Smooth cubic ease-out deceleration
      const eased = 1 - Math.pow(1 - t, 3)
      const pos = fromIdx + (toIdx - fromIdx) * eased
      currentIdxRef.current = pos
      el.style.transform = `translate3d(0, -${pos * 1.2}em, 0)`

      if (t >= 0.85) {
        el.classList.remove('is-rolling')
      }

      if (t < 1) {
        rafRef.current = requestAnimationFrame(step)
      } else {
        currentIdxRef.current = digit
        el.classList.remove('is-rolling')
        el.style.transform = `translate3d(0, -${digit * 1.2}em, 0)`
        rafRef.current = null
      }
    }

    rafRef.current = requestAnimationFrame(step)

    return () => {
      if (rafRef.current) {
        cancelAnimationFrame(rafRef.current)
        rafRef.current = null
      }
    }
  }, [digit, duration, isInitial, reducedMotion])

  return (
    <span className="rolling-digit-viewport" aria-hidden="true">
      <span ref={trackRef} className="rolling-digit-track">
        {DIGIT_STRIP.map((d, i) => (
          <span key={i} className="rolling-digit-cell">
            {d}
          </span>
        ))}
      </span>
    </span>
  )
})

export const RollingNumber = memo(function RollingNumber({
  value,
  duration = 1200,
  isInitial = false,
  className = '',
}) {
  const reducedMotion = usePrefersReducedMotion()

  const formatted = useMemo(() => {
    if (typeof value !== 'number' || Number.isNaN(value)) return '—'
    return Math.round(value).toLocaleString('en-IN')
  }, [value])

  if (formatted === '—') {
    return <span className={className}>—</span>
  }

  if (reducedMotion) {
    return (
      <span className={`rolling-number ${className}`.trim()} aria-label={formatted}>
        {formatted}
      </span>
    )
  }

  const chars = Array.from(formatted)
  const totalChars = chars.length

  return (
    <span className={`rolling-number ${className}`.trim()} aria-label={formatted}>
      {chars.map((ch, idx) => {
        const posFromRight = totalChars - 1 - idx
        if (ch >= '0' && ch <= '9') {
          // Subtle odometer stagger: higher place values settle slightly earlier
          const digitDuration = Math.max(600, duration - Math.min(posFromRight, 5) * 45)
          return (
            <RollingDigit
              key={`d-${posFromRight}`}
              digit={Number(ch)}
              duration={digitDuration}
              isInitial={isInitial}
              reducedMotion={reducedMotion}
            />
          )
        }
        return (
          <span key={`s-${posFromRight}`} className="rolling-sep" aria-hidden="true">
            {ch}
          </span>
        )
      })}
    </span>
  )
})

export default RollingNumber
