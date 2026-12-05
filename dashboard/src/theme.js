import { createContext, useContext } from 'react'

// Chart palettes per theme (validated reference palette; dark steps are selected, not flipped).
export const PALETTES = {
  light: {
    surface: '#ffffff', grid: '#e7e9ee', axis: '#c2c6cf', ink: '#14181f', ink2: '#5f6673',
    s1: '#257de0', s2: '#f47230', s8: '#ec4647',
    good: '#0aac23', critical: '#dc3c3d',
    // ordinal blue ramp for risk score 1..5 and regime calm..crisis (step 250 -> 650)
    ramp: ['#84b9f3', '#519ced', '#257de0', '#1b64be', '#0f4a96'],
    band: 'rgba(37,125,224,0.14)',
  },
  dark: {
    surface: '#151b26', grid: '#283141', axis: '#3d4757', ink: '#eef1f6', ink2: '#9aa3b2',
    s1: '#338ced', s2: '#e76624', s8: '#eb6263',
    good: '#0aac23', critical: '#dc3c3d',
    ramp: ['#1757ac', '#2370cd', '#338ced', '#6aabf1', '#9dc8f7'],
    band: 'rgba(51,140,237,0.22)',
  },
}

export const ThemeContext = createContext({ mode: 'light', c: PALETTES.light, toggle: () => {} })
export const useTheme = () => useContext(ThemeContext)

// Shared recharts chrome
export const axisProps = (c) => ({
  stroke: c.axis, tickLine: false, tick: { fill: c.ink2, fontSize: 11 }, axisLine: { stroke: c.axis },
})
export const gridProps = (c) => ({ stroke: c.grid, strokeDasharray: '0', vertical: false })
