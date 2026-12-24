<template>
  <svg class="stack" viewBox="0 0 310 188" fill="none" aria-hidden="true">
    <defs>
      <linearGradient id="surface" x1="0" y1="0" x2="0.9" y2="1">
        <stop stop-color="#94caff"/><stop offset="1" stop-color="#336cf1"/>
      </linearGradient>
      <linearGradient id="rim">
        <stop stop-color="#58a9ff"/><stop offset=".5" stop-color="#467ff9"/>
        <stop offset=".51" stop-color="#275ce0"/><stop offset="1" stop-color="#448afa"/>
      </linearGradient>
      <g id="plate" stroke-linejoin="round">
        <path d="M94 61v10q0 4 5 7l75 38q6 3 12 0l75-38q5-3 5-7V61Z" fill="url(#rim)"/>
        <path d="M99 55l75-38q6-3 12 0l75 38q10 6 0 12l-75 38q-6 3-12 0L99 67q-10-6 0-12Z" fill="url(#surface)" stroke="#d2edff" stroke-width="1.5"/>
        <path d="M113 61l67-34 67 34-67 34Z" stroke="white" opacity=".45"/>
      </g>
    </defs>
    <g stroke="#a4c8ff" stroke-width="1" opacity=".8">
      <path d="M28 100l137 70 144-73M40 65l123 63L302 58M54 130l113-58 122 63M22 80l105-53M211 168l90-46"/>
      <path d="M94 39v105M180 3v180M266 39v105" stroke-dasharray="3 5"/>
    </g>
    <use href="#plate" y="52" opacity=".38"/><use href="#plate" y="27" opacity=".65"/><use href="#plate"/>
    <g transform="translate(180 61) scale(1 .53)" stroke="white" stroke-width="3" stroke-linejoin="round">
      <path d="M-32 0 -16-28H16L32 0 16 28H-16Z" fill="#e1f2ff" fill-opacity=".26"/>
      <circle r="14"/><circle r="5" fill="white"/>
    </g>
    <g fill="#78afff"><circle cx="40" cy="65" r="3"/><circle cx="165" cy="170" r="3"/>
      <circle cx="289" cy="135" r="3"/><circle cx="127" cy="27" r="3"/></g>
  </svg>
</template>
