const india = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', hourCycle: 'h23', timeZone: 'Asia/Kolkata' })

export function currentMeal(now = new Date()) {
  const hour = Number(india.format(now))
  if (hour < 5 || hour >= 23) return 'Late night'
  if (hour < 11) return 'Breakfast'
  if (hour < 16) return 'Lunch'
  if (hour < 18) return 'Evening snacks'
  return 'Dinner'
}
