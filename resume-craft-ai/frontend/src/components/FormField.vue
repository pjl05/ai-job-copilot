<script setup lang="ts">
/**
 * FormField — label + input primitive.
 *
 * A minimal wrapper around <input> that renders an optional label
 * above and forwards the v-model contract. Keeps the
 * JobRecommendationPage template tidy by collapsing 6 lines of
 * <input> markup into a single tag.
 *
 * Props are split into two class slots:
 *   - classOnInput   applied to the <input> itself (e.g. span-2 cols)
 *   - classOnWrapper applied to the <label> (e.g. flex-1 to share row)
 */
defineProps<{
  modelValue?: string
  label?: string
  placeholder?: string
  type?: string
  classOnInput?: string
  classOnWrapper?: string
}>()

defineEmits<{
  (e: 'update:modelValue', value: string): void
}>()
</script>

<template>
  <label :class="['block space-y-1.5', classOnWrapper]">
    <span
      v-if="label"
      class="block text-[10px] tracking-widest text-zinc-500 uppercase"
    >
      {{ label }}
    </span>
    <input
      :type="type ?? 'text'"
      :value="modelValue"
      :placeholder="placeholder"
      :class="[
        'w-full px-3 py-2.5 text-sm bg-zinc-900/80',
        'border border-white/10 rounded-lg',
        'text-zinc-100 placeholder:text-zinc-600',
        'focus:outline-none focus:border-[#00ffcc]/60 focus:bg-zinc-900',
        'transition-colors',
        classOnInput,
      ]"
      @input="$emit('update:modelValue', ($event.target as HTMLInputElement).value)"
    />
  </label>
</template>