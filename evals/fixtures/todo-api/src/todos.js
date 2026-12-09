export function filterByTag(todos, tag) {
  return todos.filter((t) => Array.isArray(t.tags) && t.tags.includes(tag));
}
