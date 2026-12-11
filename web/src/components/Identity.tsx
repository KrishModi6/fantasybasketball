import { useId } from "react";
import type { Position } from "../lib/five";

/** A half court at 10 SVG units per foot. */
export function Hardwood() {
  const id = useId();
  return <svg className="hardwood" viewBox="0 0 532 500" aria-hidden="true">
    <defs>
      <pattern id={id} width="132" height="74" patternUnits="userSpaceOnUse">
        {Array.from({length: 8}, (_, i) => <g key={i}>
          <rect x="0" y={i * 9.25} width="132" height="9.25" fill={i % 3 ? "#000" : "#fff"} opacity={0.006 * (1 + i % 4)} />
          <path d={`M0 ${i * 9.25}h132 M${(i * 53) % 132} ${i * 9.25}v9.25`} stroke="#000" strokeOpacity=".24" strokeWidth=".6" />
        </g>)}
      </pattern>
      <clipPath id={id + "key"}><rect width="500" height="470" /></clipPath>
    </defs>
    <rect width="532" height="500" fill={`url(#${id})`} />
    <g transform="translate(16 15)" stroke="currentColor" strokeWidth="1.6" fill="none">
      <rect width="500" height="470" />
      <g clipPath={`url(#${id}key)`}>
        <path d="M30 0v142A237.5 237.5 0 0 0 470 142V0" className="arc" />
        <path d="M170 0v190h160V0" fill="currentColor" fillOpacity=".095" />
        <path d="M190 0v190M310 0v190M190 190a60 60 0 0 0 120 0" />
        <path d="M190 190a60 60 0 0 1 120 0" strokeDasharray="12 9" />
        <path d="M210 40v12.5a40 40 0 0 0 80 0V40" />
        <path d="M220 40h60m-30 0v5" strokeWidth="3" />
        <circle cx="250" cy="52.5" r="7.5" strokeWidth="3" />
        {[0, 500].map(x => <g key={x} transform={`translate(${x}) scale(${x ? -1 : 1} 1)`}>
          <path d="M140 0v5M0 280h28M0 330h9M0 40h9M160 70h10M160 80h10M160 110h10M160 140h10M160 170h10" />
        </g>)}
        <circle cx="250" cy="470" r="60" />
        <circle cx="250" cy="470" r="20" />
      </g>
    </g>
  </svg>;
}

export function Jersey({ position }: { position: Position }) {
  return <svg viewBox="0 0 56 60" className="jersey" aria-hidden="true">
    <path fill="currentColor" d="M3 25Q12 20 10 5L20 1Q28 11 36 1L46 5Q44 20 53 25L51 56Q28 61 5 56Z" />
    <path d="M13 5Q15 20 4 27M43 5Q41 20 52 27M18 2Q28 17 38 2M5 52Q28 57 51 52"
      fill="none" stroke="var(--uniform-trim)" strokeWidth="2" />
    <text x="28" y="39" fontFamily="var(--display)" textAnchor="middle" fontSize="21" fontWeight="700" fill="var(--uniform-trim)">{position}</text>
  </svg>;
}
