import type { CSSProperties } from "react";

const paths = {
  upload: <path d="M12 16V3m-5 5 5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4" />,
  clip: <path d="M17.5 8 9 16.5a2 2 0 0 1-2.8-2.8l9.1-9.1a4 4 0 0 1 5.6 5.6l-9.6 9.6a6 6 0 0 1-8.5-8.5l9.5-9.5" />,
  compare: <><rect x="2.5" y="4" width="8" height="16" rx="1.5"/><rect x="13.5" y="4" width="8" height="16" rx="1.5"/></>,
  window: <><path d="M10 5H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-5" /><rect x="12" y="3" width="10" height="8" rx="1.4"/><path d="m7 16 5-5" /></>,
  "panel-right": <><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/></>,
  "panel-bottom": <><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 14h18"/></>,
  layout: <><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M14 9v12"/></>,
  show: <><path d="M2 12Q12 -3 22 12Q12 27 2 12Z"/><circle cx="12" cy="12" r="3" /></>,
  hide: <path d="M3 3l18 18M9 5q8-2 13 7l-3 4M6 6l-4 6q5 9 14 6M10 10q-2 4 4 4"/>,
  overview: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></>,
  copy: <><rect x="8" y="8" width="12" height="13" rx="2" /><path d="M15 5V4a1 1 0 0 0-1-1H5a2 2 0 0 0-2 2v10a1 1 0 0 0 1 1h1" /></>,
  reply: <path d="m10 5-7 6 7 6v-4c5 0 8 1 11 5-1-7-4-9-11-9Z" />,
  quote: <path d="M10 6H5v6h5v-2c0 4-1 6-5 8M20 6h-5v6h5v-2c0 4-1 6-5 8" />,
  locate: <><circle cx="12" cy="12" r="6" /><path d="M12 2v4m0 12v4M2 12h4m12 0h4" /></>,
  library: <path d="M4 4v16M9 4v16M14 4l5 16M2 20h20" />,
  folder: (
    <path d="M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
  ),
  user: (
    <>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21v-2a8 8 0 0 1 16 0v2" />
    </>
  ),
  search: (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="m16 16 4.5 4.5" />
    </>
  ),
  minus: <path d="M5 12h14" />,
  home: <path d="M3 11 12 3l9 8M5 9v11h5v-6h4v6h5V9" />,
  plus: <path d="M12 5v14M5 12h14" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  "chevron-left": <path d="m14 5-7 7 7 7" />,
  "chevron-right": <path d="m10 5 7 7-7 7" />,
  "chevron-down": <path d="m5 9 7 7 7-7" />,
  "chevron-up": <path d="m5 15 7-7 7 7" />,
  grip: (
    <>
      <path
        d="M8 5h.01M16 5h.01M8 12h.01M16 12h.01M8 19h.01M16 19h.01"
        strokeWidth="3"
      />
    </>
  ),
  play: <path d="m8 5 11 7-11 7Z" />,
  pause: <path d="M8 5v14M16 5v14" strokeWidth="3" />,
  stop: <rect x="6" y="6" width="12" height="12" rx="1" />,
  check: <path d="m5 12 4 4L19 6" />,
  settings: (
    <>
      <path d="M4 6h16M4 12h16M4 18h16" />
      <path d="M8 3v6m8 0v6m-6 0v6" />
    </>
  ),
  "arrow-right": <path d="M4 12h16m-6-6 6 6-6 6" />,
  "arrow-left": <path d="M20 12H4m6-6-6 6 6 6" />,
  "panel-left": (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M9 4v16" />
    </>
  ),
  undock: (
    <>
      <path d="M14 3h7v7m0-7-9 9" />
      <path d="M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5" />
    </>
  ),
  expand: <path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5" />,
  contract: <path d="M3 8h5V3m8 0v5h5M8 21v-5H3m13 5v-5h5" />,
  chat: (
    <path d="M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-6 4V6a2 2 0 0 1 2-2Z" />
  ),
  flask: (
    <>
      <path d="M9 3h6M10 3v7L4.5 19a1.3 1.3 0 0 0 1.1 2h12.8a1.3 1.3 0 0 0 1.1-2L14 10V3M7 15h10" />
    </>
  ),
  chart: <path d="M4 3v17h17M8 15V9m5 6V5m5 10v-4" />,
  tree: (
    <>
      <path d="M4 12h7M11 5v14m0-14h9M11 19h9" />
      <circle cx="3" cy="12" r="1" />
      <circle cx="21" cy="5" r="1" />
      <circle cx="21" cy="19" r="1" />
    </>
  ),
  map: (
    <>
      <path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3ZM9 3v15M15 6v15" />
    </>
  ),
  table: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M3 9h18M3 14h18M10 4v16" />
    </>
  ),
  history: <path d="M3 11a9 9 0 1 1 2.7 7M3 4v7h7m2-4v5l3 2" />,
  more: (
    <>
      <circle cx="5" cy="12" r="1" />
      <circle cx="12" cy="12" r="1" />
      <circle cx="19" cy="12" r="1" />
    </>
  ),
  filter: <path d="M3 5h18l-7 8v6l-4 2v-8Z" />,
  sort: <path d="M7 4v16m-4-4 4 4 4-4M17 20V4m-4 4 4-4 4 4" />,
  edit: (
    <>
      <path d="m4 15-1 6 6-1L21 8l-5-5ZM13 6l5 5" />
    </>
  ),
  trash: (
    <>
      <path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7" />
    </>
  ),
  info: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v6m0-10v.01" />
    </>
  ),
  book: (
    <>
      <path d="M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1Zm0 0v15" />
    </>
  ),
  link: (
    <>
      <path
        d="m10 14 4-4m-6 7-2 2a4 4 0 0 1-6-6l5-5a4 4 0 0 1 6 0m2-1 2-2a4 4 0 0 1 6 6l-5 5a4 4 0 0 1-6 0"
        transform="translate(1 0)"
      />
    </>
  ),
  download: <path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5" />,
  loader: <path d="M21 12a9 9 0 1 1-9-9" />,
} as const;

export type IconName = keyof typeof paths;

/** The arrow describes the next action, matching aria-expanded on the button. */
export function DisclosureIcon({ expanded, size }: { expanded: boolean; size: number }) {
  return <Icon name={expanded ? "chevron-up" : "chevron-down"} size={size} />;
}

export function Icon({
  name,
  size = 18,
  className,
  style,
}: {
  name: IconName;
  size?: number;
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <svg
      className={className ? `ui-icon ${className}` : "ui-icon"}
      style={style}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {paths[name]}
    </svg>
  );
}
