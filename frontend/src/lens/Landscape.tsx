import { memo, useId } from 'react'

export function Mark() {
  const gradient = useId()
  return (
    <svg aria-hidden="true" viewBox="0 0 40 40" width="37" height="37">
      <defs>
        <linearGradient id={gradient} x2=".8" y2="1">
          <stop stopColor="#73beff" />
          <stop offset="1" stopColor="#2145cc" />
        </linearGradient>
      </defs>
      <path
        fill={'url(#' + gradient + ')'}
        d="M1 31 16 5Q19 0 22 5L38 32Q40 36 35 36H29L19 17 10 32Q9 35 5 35H3Q-1 35 1 31"
      />
      <path d="m12 34 9-14 7 14z" fill="#1c3cb2" />
      <path d="M8 34Q17 24 33 19Q16 31 14 36H8" fill="#f5f9ff" />
    </svg>
  )
}

// Small, deterministic ridges keep the original illustration crisp at any zoom.
function ridge(points: number[], k: number) {
  const n = points.length - 1
  const line = Array.from({ length: 601 }, (_, i) => {
    const u = (i * n) / 600,
      a = Math.floor(u),
      w = u - a
    const h = points[a] * (1 - w) + (points[a + 1] || 0) * w
    const y =
      h +
      Math.sin(i * 0.21 + k) * 2 +
      Math.sin(i * 0.068 + k) * 3 +
      Math.sin(i * 1.23 + k) * 1.4 +
      Math.sin(i * 2.71) * 0.9
    return i * 2 + ',' + y.toFixed(1)
  })
  return 'M0,360 L' + line.join(' ') + ' V360Z'
}
const layers = [
  [
    '#ceddf9',
    [
      281, 263, 216, 236, 221, 242, 219, 225, 195, 180, 197, 153, 164, 138, 151,
      124, 142, 132, 143, 119, 140,
    ],
  ],
  [
    '#9cbdfa',
    [
      280, 293, 261, 254, 262, 233, 245, 237, 215, 231, 209, 219, 192, 164, 174,
      153, 170, 145, 170, 155, 126,
    ],
  ],
  [
    '#6696ef',
    [
      311, 283, 267, 290, 301, 274, 263, 235, 250, 231, 242, 218, 209, 185, 198,
      175, 189, 184, 165, 140, 150,
    ],
  ],
  [
    '#4276da',
    [
      332, 305, 325, 294, 300, 279, 290, 266, 271, 243, 253, 226, 223, 239, 219,
      212, 198, 178, 182, 167, 157,
    ],
  ],
  [
    '#244fbd',
    [
      334, 322, 330, 303, 307, 304, 285, 267, 257, 268, 268, 257, 247, 243, 235,
      248, 230, 209, 201, 181, 171,
    ],
  ],
] as [string, number[]][]
export const Landscape = memo(function Landscape() {
  return (
    <svg
      className="vista"
      aria-hidden="true"
      preserveAspectRatio="none"
      viewBox="0 0 1200 360"
    >
      <defs>
        <linearGradient id="sky" x2="0" y2="1">
          <stop stopColor="#e5efff" />
          <stop offset=".46" stopColor="#f3f7ff" />
          <stop offset="1" stopColor="#fafbfe" />
        </linearGradient>
        <radialGradient id="dawn">
          <stop stopColor="#ffdfba" />
          <stop offset="1" stopColor="#fff0da" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="sun" x2="0" y2="1">
          <stop stopColor="#ffba80" />
          <stop offset="1" stopColor="#fff1d6" />
        </linearGradient>
        <linearGradient id="veil">
          <stop stopColor="#fafbfe" />
          <stop offset=".28" stopColor="#fafbfe" stopOpacity=".97" />
          <stop offset=".72" stopColor="#fafbfe" stopOpacity="0" />
        </linearGradient>
        <linearGradient id="fog" x2="0" y2="1">
          <stop offset=".5" stopColor="#fafbfe" stopOpacity="0" />
          <stop offset=".96" stopColor="#fafbfe" />
        </linearGradient>
        {layers.map(([color], i) => (
          <linearGradient key={i} id={'ridge' + i} x2="0" y2="1">
            <stop stopColor={color} />
            <stop offset=".63" stopColor="#ebf4ff" stopOpacity=".8" />
          </linearGradient>
        ))}
      </defs>
      <path fill="url(#sky)" d="M0 0H1200V360H0Z" />
      <ellipse cx="868" cy="144" rx="344" ry="149" fill="url(#dawn)" />
      <circle cx="868" cy="141" r="43" fill="url(#sun)" />
      {layers.map(([, points], i) => (
        <path key={i} fill={'url(#ridge' + i + ')'} d={ridge(points, i)} />
      ))}
      <path
        fill="#365987"
        d="M769 115q7-2 11 2q1-5 9-7q-6 3-8 10q-6-5-12-5M750 132q5-1 8 2q1-4 6-5q-4 2-6 7q-4-4-8-4M795 128q5-2 9 1q2-5 7-6q-5 4-6 8z"
      />
      <path fill="url(#veil)" d="M0 0H1200V360H0Z" />
      <path fill="url(#fog)" d="M0 0H1200V360H0Z" />
    </svg>
  )
})

export function MiniChart({ i }: { i: number }) {
  const color = ['#426ceb', '#0e967e', '#9661df'][i]
  const trend = [
    [46, 40, 41, 35, 39, 37, 44, 41, 33, 39, 35, 40, 32, 34, 26, 28, 17, 21, 8],
    [
      48, 39, 42, 31, 33, 26, 30, 24, 25, 19, 21, 17, 12, 22, 28, 27, 20, 22,
      12,
    ],
    [40, 43, 30, 34, 25, 29, 24, 21, 30, 33, 25, 27, 20, 24, 13, 15, 7, 13, 8],
  ][i]
  const path = 'M' + trend.map((h, j) => j * 15 + ',' + h).join(' ')
  return (
    <svg
      className="mini"
      aria-hidden="true"
      viewBox="0 0 270 70"
      preserveAspectRatio="none"
    >
      <defs>
        <linearGradient id={'wash' + i} x2="0" y2="1">
          <stop stopColor={color} stopOpacity=".24" />
          <stop offset="1" stopColor={color} stopOpacity=".01" />
        </linearGradient>
      </defs>
      {i === 0 && (
        <path
          stroke={color}
          opacity=".4"
          strokeDasharray="4 3"
          d="M0 32H266M0 45H201"
        />
      )}
      {i === 1 && (
        <path
          stroke={color}
          strokeWidth="1.4"
          opacity=".55"
          fill="none"
          strokeDasharray="5 3"
          d="M0 53Q130 25 270 24"
        />
      )}
      {i === 2 && (
        <path
          stroke="#9675be"
          opacity=".55"
          strokeDasharray="4 3"
          fill="none"
          d="M0 40L35 34 52 39 79 32 110 41 146 37 159 43 175 40 206 49 220 44 250 54 270 49"
        />
      )}
      <path d={path + 'V70H0Z'} fill={'url(#wash' + i + ')'} />
      <path
        d={path}
        fill="none"
        stroke={color}
        strokeWidth="2"
        strokeLinejoin="round"
      />
    </svg>
  )
}
