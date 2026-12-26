import { test } from 'node:test'
import assert from 'node:assert/strict'
import { initialValues, validate, profilePatch, preferences, allergenKey, diets } from '../src/profile.js'

const profile = {
  email: 'test@example.com', city: 'Mumbai', address: 'Test road',
  lat: '19.00', lng: '72.00', diet: 'veg', default_budget: 350, allergens: ['milk', 'sesame'],
}

test('registration validates credentials and all four diet values', () => {
  for (const diet of Object.keys(diets)) {
    const values = { ...initialValues(profile), diet, password: 'a'.repeat(15) }
    assert.deepEqual(validate(values, 'register'), {})
    assert.ok(validate({ ...values, password: 'a'.repeat(14) }, 'register').password)
    assert.deepEqual(preferences(values), {
      city: 'Mumbai', address: 'Test road', lat: '19.00', lng: '72.00', diet,
      default_budget: 350, allergens: ['milk', 'sesame'],
    })
  }
})

test('login does not require profile fields', () => {
  assert.deepEqual(validate({ email: profile.email, password: 'a' }, 'login'), {})
  assert.ok(validate({ email: 'bad', password: '' }, 'login').email)
})

test('rejects unpaired or invalid coordinates and non-integer budgets', () => {
  const values = initialValues(profile)
  assert.ok(validate({ ...values, lat: '' }, 'profile').lat)
  assert.ok(validate({ ...values, lat: '91' }, 'profile').lat)
  assert.ok(validate({ ...values, lng: '-181' }, 'profile').lng)
  for (const amount of ['0', '-2', '1.2', '2147483648']) {
    assert.ok(validate({ ...values, default_budget: amount }, 'profile').default_budget)
  }
})

test('partial updates preserve aliases and unknown restrictions', () => {
  const values = initialValues(profile)
  assert.deepEqual(profilePatch(values, profile), {})
  assert.deepEqual(profilePatch({ ...values, diet: 'jain' }, profile), { diet: 'jain' })
  assert.deepEqual(profilePatch({ ...values, lat: '0' }, profile), { lat: '0', lng: '72.00' })
  assert.deepEqual(profilePatch({ ...values, lat: '', lng: '', default_budget: '' }, profile),
    { lat: null, lng: null, default_budget: null })
  assert.equal(allergenKey('Tree Nuts'), 'tree_nut')
  assert.equal(allergenKey('milk'), 'dairy')
  assert.equal(allergenKey('nuts'), 'nuts')
})
