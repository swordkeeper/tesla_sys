<script setup lang="ts">
const paths = {
  layers: 'M12 2 2 7l10 5 10-5z M2 12l10 5 10-5 M2 17l10 5 10-5',
  pin: 'M6 3h12l-2 3v5l3 3v1H5v-1l3-3V6Z M12 15v7',
  lock: 'M5 10h14v11H5Z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3',
  unlock: 'M5 10h14v11H5Z M8 10V7a4 4 0 0 1 8 0 M12 14v3',
  folder: 'M3 7V5a1 1 0 0 1 1-1h6l2 2h8a1 1 0 0 1 1 1v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z M3 10h18',
  overview: 'M3 3h7v8H3z M14 3h7v5h-7z M3 15h7v6H3z M14 12h7v9h-7z',
  star: 'M12 2.7l3 6 6.6 1-4.8 4.7 1.1 6.6-5.9-3.1L6.1 21l1.1-6.6-4.8-4.7 6.6-1z',
  analysis: 'M3 3v17h18 M7 15l4-5 4 2 6-8 M16 4h5v5',
  panel: 'M5 3.5h14a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-13a2 2 0 0 1 2-2Z M9 4v16',
  calendar: 'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Z M7.5 3v4m9-4v4 M3 10h18 M8 14h.4m3.6 0h.4m3.6 0h.4M8 17h.4m3.6 0h.4',
  refresh: 'M20.5 10a8.8 8.8 0 0 0-15.1-4L3 9m0-5v5h5m-4.5 5a8.8 8.8 0 0 0 15.1 4l2.4-3m0 5v-5h-5',
  moon: 'M21 13A9 9 0 1 1 11 3a7.3 7.3 0 0 0 10 10Z',
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0 M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5m13 13L20 20M4 20l1.5-1.5m13-13L20 4',
  search: 'M18 10.5A7.5 7.5 0 1 1 3 10.5a7.5 7.5 0 0 1 15 0ZM16 16l5 5',
  play: 'M7 4l13 8-13 8Z',
  pause: 'M6 5h3v14H6z M15 5h3v14h-3z',
  expand: 'M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5',
  shrink: 'M8 4v5H3m18 0h-5V4M8 20v-5H3m18 0h-5v5',
  close: 'M5 5l14 14 M5 19L19 5',
  pulse: 'M2 12h5l3-8 4 16 3-8h5',
}
defineProps<{ name: keyof typeof paths; size?: number; filled?: boolean }>()
</script>

<template>
  <svg viewBox="0 0 24 24" :width="size ?? 19" :height="size ?? 19" aria-hidden="true"
    :fill="filled ? 'currentColor' : 'none'" stroke="currentColor" stroke-width="1.75"
    stroke-linecap="round" stroke-linejoin="round">
    <path :d="paths[name]" />
  </svg>
</template>
