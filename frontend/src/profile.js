export const cities = ['Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune']
export const diets = { veg: 'Vegetarian', nonveg: 'Non-vegetarian', jain: 'Jain', eggetarian: 'Eggetarian' }
export const allergens = {
  dairy: 'Dairy', egg: 'Egg', gluten: 'Gluten', peanut: 'Peanuts',
  shellfish: 'Shellfish', soy: 'Soy', tree_nut: 'Tree nuts',
}

const aliases = { milk: 'dairy', eggs: 'egg', peanuts: 'peanut', tree_nuts: 'tree_nut' }

export function allergenKey(label) {
  const key = label.trim().toLowerCase().replace(/[ -]+/g, '_')
  return aliases[key] || key
}

export function initialValues(profile = {}) {
  return {
    email: profile.email ?? '', password: '', city: profile.city ?? '',
    address: profile.address ?? '', diet: profile.diet ?? '',
    allergens: profile.allergens ?? [], default_budget: String(profile.default_budget ?? ''),
    lat: String(profile.lat ?? ''), lng: String(profile.lng ?? ''),
  }
}

export function validate(values, mode) {
  const errors = {}
  if (mode !== 'profile') {
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(values.email.trim())) errors.email = 'Enter a valid email.'
    if (!values.password) errors.password = 'Enter your password.'
    else if (mode === 'register' && [...values.password].length < 15) errors.password = 'Use at least 15 characters.'
    if ([...values.password].length > 128) errors.password = 'Use up to 128 characters.'
  }
  if (mode === 'login') return errors
  if (!values.city.trim()) errors.city = 'Select your city.'
  if (!values.address.trim()) errors.address = 'Enter a delivery address.'
  if (!values.diet) errors.diet = 'Select your dietary preference.'
  const amount = Number(values.default_budget)
  if (values.default_budget && (!Number.isInteger(amount) || amount <= 0 || amount > 2147483647)) {
    errors.default_budget = 'Enter a positive whole number of rupees.'
  }
  if (Boolean(values.lat) !== Boolean(values.lng)) {
    errors[values.lat ? 'lng' : 'lat'] = 'Enter both coordinates or clear both.'
  }
  for (const [key, max] of [['lat', 90], ['lng', 180]]) {
    if (values[key] && (!Number.isFinite(Number(values[key])) || Math.abs(Number(values[key])) > max)) {
      errors[key] = 'Enter a value from −' + max + ' to ' + max + '.'
    }
  }
  return errors
}

export function preferences(values) {
  return {
    city: values.city.trim(), address: values.address.trim(), diet: values.diet,
    allergens: values.allergens, default_budget: values.default_budget ? Number(values.default_budget) : null,
    lat: values.lat || null, lng: values.lng || null,
  }
}

export function profilePatch(values, profile) {
  const next = preferences(values)
  const original = preferences(initialValues(profile))
  const patch = {}
  for (const key of ['city', 'address', 'diet', 'default_budget', 'allergens']) {
    if (JSON.stringify(next[key]) !== JSON.stringify(original[key])) patch[key] = next[key]
  }
  if (next.lat !== original.lat || next.lng !== original.lng) {
    patch.lat = next.lat
    patch.lng = next.lng
  }
  return patch
}
