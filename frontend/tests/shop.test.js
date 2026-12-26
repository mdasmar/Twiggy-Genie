import test from 'node:test'
import assert from 'node:assert/strict'
import { matchesDish, restaurantQuery, restrictionPatch } from '../src/shop.js'

test('discovery respects the active order override and strict limits', () => {
  const profile = { city: 'Delhi', default_budget: 200 }
  const cart = { current_budget: 500, budget_under: true }
  const search = restaurantQuery({ budget: '600' }, profile, cart)
  assert.deepEqual(search, { city: 'Delhi', budget: 500, under: true })
  assert.equal(restaurantQuery({ budget: '350' }, profile, cart).budget, '350')
  assert.equal(restaurantQuery({ budget: '400' }, profile, {}).budget, 200)
})

test('menu applies additional filters without raising the cart limit', () => {
  const dish = { price: 200, veg_type: 'veg', jain_friendly: true, spice_level: 4 }
  assert.ok(matchesDish(dish, { diet: 'jain', spicy_only: true }, 200, false))
  assert.ok(!matchesDish(dish, {}, 200, true))
  assert.ok(!matchesDish(dish, { budget: '200', under: true }, 500, false))
  assert.ok(!matchesDish({ ...dish, spice_level: 0 }, { spicy_only: true }))
  assert.ok(!matchesDish({ ...dish, veg_type: 'egg' }, { diet: 'veg' }))
})

test('order edits only send changed fields and support reverting to saved limits', () => {
  const cart = { current_allergens: ['soy'], current_budget: 300, budget_under: true }
  const form = new FormData()
  form.set('allergens', 'soy')
  assert.deepEqual(restrictionPatch(form, cart), { budget: null })
  form.set('amount', '300')
  form.set('under', 'on')
  form.append('allergens', 'egg')
  assert.deepEqual(restrictionPatch(form, cart), { allergens: ['egg', 'soy'] })
})
