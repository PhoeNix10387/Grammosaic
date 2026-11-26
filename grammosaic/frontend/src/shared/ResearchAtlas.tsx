/** Decorative field-notebook motif, not a representation of research data. */
export function ResearchAtlas() {
  return (
    <svg viewBox="0 0 400 180" aria-hidden="true" focusable="false">
      <ellipse cx="204" cy="157" rx="148" ry="9" fill="var(--color-text)" opacity=".06" />
      <g transform="rotate(-7 115 90)">
        <rect x="39" y="24" width="141" height="128" rx="6" fill="var(--color-border)" />
        <rect x="45" y="18" width="141" height="128" rx="6" fill="var(--color-surface-soft)" stroke="var(--color-decoration-line)" />
        <path d="M60 50C89 22 112 76 158 38M59 72C95 43 125 95 171 64M60 98C93 67 122 120 170 91M65 122C98 96 122 139 164 118" fill="none" stroke="var(--color-decoration-line)" strokeWidth="1.4" />
        <path d="M80 107Q99 49 148 71" fill="none" stroke="var(--color-decoration-line)" strokeWidth="1.5" strokeDasharray="3 5" />
        <circle cx="80" cy="107" r="5" fill="var(--color-decoration-line)" />
        <circle cx="148" cy="71" r="5" fill="var(--color-primary)" />
      </g>
      <g transform="rotate(5 270 88)">
        <rect x="195" y="24" width="152" height="126" rx="6" fill="var(--color-selected-surface)" />
        <rect x="190" y="18" width="152" height="126" rx="6" fill="var(--color-surface)" stroke="var(--color-decoration-line)" />
        <path d="M218 111V75H250M250 50V101M250 50H290M250 101H286M290 39V64M290 39H311M290 64H311M286 91V116M286 91H310M286 116H310" fill="none" stroke="var(--color-primary)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        <g fill="var(--color-primary)"><circle cx="311" cy="39" r="3" /><circle cx="311" cy="64" r="3" /><circle cx="310" cy="91" r="3" /></g>
        <circle cx="310" cy="116" r="4" fill="var(--color-decoration-line)" />
        <path d="M203 31H226" stroke="var(--color-decoration-line)" strokeWidth="2" />
      </g>
      <path d="M171 61Q171 55 177 55H207Q213 55 213 61V78Q213 84 207 84H189L180 93V84H177Q171 84 171 78Z" fill="var(--color-primary)" />
      <path d="M181 65H203M181 73H195" stroke="var(--color-surface)" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}
