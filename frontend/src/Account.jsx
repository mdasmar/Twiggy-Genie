import { useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { Check, Eye, EyeOff, LoaderCircle, MapPin, SlidersHorizontal, UserRound, X } from 'lucide-react'
import { publicApi } from './api.js'
import { useSession } from './session.jsx'
import { allergenKey, allergens, cities, diets, initialValues, preferences, profilePatch, validate } from './profile.js'
import './account.css'

export default function Account({ mode }) {
  const { profile, login, expired, updateProfile } = useSession()
  const editing = mode === 'profile'
  const registering = mode === 'register'
  const location = useLocation()
  const [values, setValues] = useState(() => initialValues(profile ?? {}))
  const [visible, setVisible] = useState(false)
  const [errors, setErrors] = useState({})
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [keepLocation, setKeepLocation] = useState(false)
  const request = useRef(null)

  useEffect(() => () => request.current?.abort(), [])

  function change(key, value) {
    setValues(old => ({ ...old, [key]: value }))
    setSaved(false)
    if (['city', 'address', 'lat', 'lng'].includes(key)) setKeepLocation(false)
    setErrors(old => ({ ...old, [key]: '', request: '', location: '' }))
  }

  const patch = editing ? profilePatch(values, profile) : null
  const confirmLocation = editing && (patch.address || patch.city) && values.lat && !('lat' in patch)
  const unknown = values.allergens.filter(label => !Object.hasOwn(allergens, allergenKey(label)))

  async function submit(event) {
    event.preventDefault()
    if (saving) return
    const issues = validate(values, mode)
    if (confirmLocation && !keepLocation) issues.location = 'Confirm, change or clear the saved coordinates.'
    setErrors(issues)
    if (Object.keys(issues).length) {
      event.currentTarget.elements[Object.keys(issues)[0]]?.focus()
      return
    }
    const controller = new AbortController()
    request.current = controller
    setSaving(true)
    let registered = false
    try {
      if (editing) {
        if (confirmLocation) Object.assign(patch, { lat: values.lat, lng: values.lng })
        const updated = await updateProfile(patch, controller.signal)
        if (updated) {
          setValues(initialValues(updated))
          setSaved(true)
        }
      } else {
        const credentials = { email: values.email.trim(), password: values.password }
        if (registering) {
          await publicApi.request('/api/auth/register', {
            method: 'POST', body: { ...credentials, ...preferences(values) },
            auth: false, signal: controller.signal,
          })
          registered = true
        }
        await login(credentials, controller.signal)
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        const message = registered ? 'Account created. Please sign in to continue.' : error.message
        setErrors({ request: message, ...error.fields })
      }
    } finally {
      if (!controller.signal.aborted) setSaving(false)
    }
  }

  function field(name, label, options = {}) {
    const { choices, hint, ...props } = options
    const input = {
      id: name, name, value: values[name], onChange: e => change(name, e.target.value),
      'aria-invalid': Boolean(errors[name]),
      'aria-describedby': errors[name] || hint ? name + '-hint' : undefined, ...props,
    }
    return <div className="field">
      <label htmlFor={name}>{label}</label>
      {choices ? <select {...input}>
        <option value="">Choose one</option>
        {Object.entries(choices).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select> : name === 'password' ? <div className="secret-field">
        <input {...input} type={visible ? 'text' : 'password'} />
        <button type="button" className="icon" aria-label={visible ? 'Hide password' : 'Show password'}
          onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={19} /> : <Eye size={19} />}</button>
      </div> : <input {...input} />}
      {(errors[name] || hint) && <small id={name + '-hint'} className={errors[name] ? 'issue' : ''}>
        {errors[name] || hint}
      </small>}
    </div>
  }

  function toggle(label) {
    const has = values.allergens.some(item => allergenKey(item) === allergenKey(label))
    change('allergens', has
      ? values.allergens.filter(item => allergenKey(item) !== allergenKey(label))
      : [...values.allergens, label])
  }

  const cityList = cities.includes(values.city) || !values.city ? cities : [...cities, values.city]
  return <section className={'account ' + mode}>
    {!editing && <Link className="brand" to="/">
      <img src="/genie.svg" width="40" height="40" alt="" /><span>Twiggy <b>Genie</b></span>
    </Link>}
    <form onSubmit={submit} noValidate>
      {!editing && <>
        <h1>{registering ? 'Create your account' : 'Welcome back'}</h1>
        <p>{registering ? 'Help Genie find food that fits your preferences.' : 'Sign in to your Twiggy Genie account.'}</p>
        {expired && !registering && <p className="issue" role="alert">Your session expired. Please sign in again.</p>}
      </>}
      <fieldset disabled={saving}>
        {editing && <legend><UserRound /> Account</legend>}
        {field('email', 'Email', { type: 'email', autoComplete: 'email', readOnly: editing, required: !editing })}
        {!editing && field('password', 'Password', {
          autoComplete: registering ? 'new-password' : 'current-password', required: true,
          hint: registering ? 'Use 15–128 characters.' : '',
        })}
      </fieldset>

      {mode !== 'login' && <>
        <fieldset disabled={saving}>
          <legend><MapPin /> Delivery</legend>
          {field('city', 'City', { choices: Object.fromEntries(cityList.map(c => [c, c])), required: true })}
          {field('address', 'Delivery address', { autoComplete: 'street-address', required: true })}
          <div className="pair">
            {field('lat', 'Latitude', { type: 'number', step: 'any' })}
            {field('lng', 'Longitude', { type: 'number', step: 'any' })}
          </div>
          <small>Optional now. Both coordinates are needed for delivery estimates and checkout.</small>
          {confirmLocation && <label className="confirm-location">
            <input type="checkbox" name="location" checked={keepLocation}
              onChange={e => { setKeepLocation(e.target.checked); setErrors({}) }} />
            My saved coordinates still match this address.
          </label>}
          {errors.location && <small className="issue">{errors.location}</small>}
        </fieldset>
        <fieldset disabled={saving}>
          <legend><SlidersHorizontal /> Food preferences</legend>
          <div className="pair">
            {field('diet', 'Diet', { choices: diets, required: true })}
            {field('default_budget', 'Default budget (₹)', { type: 'number', step: 1, min: 1, placeholder: 'Optional' })}
          </div>
          <div className="field">
            <span>Allergens to avoid</span>
            <div className="chips">
              {Object.entries(allergens).map(([key, label]) => {
                const active = values.allergens.some(item => allergenKey(item) === key)
                return <button type="button" key={key} aria-pressed={active} onClick={() => toggle(key)}>
                  {active && <Check size={15} />}{label}
                </button>
              })}
              {unknown.map(label => <button type="button" key={label} onClick={() => toggle(label)}
                aria-label={'Remove ' + label}>{label}<X size={15} /></button>)}
            </div>
            <small>Choose peanuts, tree nuts or both. Other allergens are not tracked. Catalogue records may be incomplete.</small>
            {unknown.length > 0 && <small className="issue">Unrecognized restrictions can block ordering. Review them before removing any.</small>}
          </div>
        </fieldset>
      </>}
      {errors.request && <p role="alert" className="issue">{errors.request}</p>}
      {saved && <p role="status" className="saved"><Check size={17} /> Preferences saved</p>}
      <button className="primary submit" disabled={saving || (editing && !Object.keys(patch).length)}>
        {saving && <LoaderCircle className="spin" size={18} />}
        {saving ? 'Please wait…' : editing ? 'Save changes' : registering ? 'Create account' : 'Sign in'}
      </button>
      {!editing && <p className="switch">
        {registering ? 'Already have an account? ' : 'New to Twiggy Genie? '}
        <Link to={registering ? '/login' : '/register'} state={location.state}>
          {registering ? 'Sign in' : 'Create account'}
        </Link>
      </p>}
    </form>
  </section>
}
