import { useEffect, useState } from 'react'
import { health } from './api'

/** True on a public demo server, where uploads, new claims and failure drills are turned off. */
export function usePublicDemo() {
  const [on, setOn] = useState(false)
  useEffect(() => { health().then((h) => setOn(!!h.public_demo)) }, [])
  return on
}
