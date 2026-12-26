export function restaurantQuery(filters, profile, cart) {
  const query = { city: profile.city, ...filters }
  if (filters.budget) {
    const limit = cart.current_budget ?? profile.default_budget
    if (limit != null && Number(filters.budget) >= limit) {
      query.budget = limit
      query.under = cart.budget_under || (Number(filters.budget) === limit && filters.under)
    }
  }
  return query
}

export function matchesDish(dish, query, limit, strict) {
  if (limit != null && (dish.price > limit || (strict && dish.price === limit))) return false
  if (query.budget && (dish.price > query.budget || (query.under && dish.price === Number(query.budget)))) return false
  if (query.spicy_only && dish.spice_level < 4) return false
  if (query.diet === 'veg' && dish.veg_type !== 'veg') return false
  if (query.diet === 'jain' && !(dish.veg_type === 'veg' && dish.jain_friendly)) return false
  if (query.diet === 'eggetarian' && dish.veg_type === 'nonveg') return false
  return true
}

export function restrictionPatch(form, cart) {
  const patch = {}
  const amount = Number(form.get('amount')) || null
  const under = Boolean(amount && form.get('under'))
  if (amount !== cart.current_budget || under !== cart.budget_under) {
    patch.budget = amount ? { amount, under } : null
  }
  const allergens = form.getAll('allergens').sort()
  if (JSON.stringify(allergens) !== JSON.stringify([...cart.current_allergens].sort())) patch.allergens = allergens
  return patch
}
