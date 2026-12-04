import React from "react"
import { DISPLAY_SCALES, canScaleDisplay, loadDisplayScale, saveDisplayScale } from "../data/displayScale"
import { SettingRow } from "./SettingRow"

// Settings: the whole screen's size on this phone / tablet (data/displayScale.ts).
export function DisplaySizeRow() {
  const [scale, setScale] = React.useState(loadDisplayScale)
  if (!canScaleDisplay()) return null
  return (
    <SettingRow label="Display size" value={String(scale)}
      options={DISPLAY_SCALES.map(s => [String(s), `${Math.round(s * 100)}%`] as [string, string])}
      onChange={v => { setScale(Number(v)); saveDisplayScale(Number(v)) }} />
  )
}
