export const stages = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']
export const canCancel = status => status === 'PLACED' || status === 'ACCEPTED'
export const activeOrder = order => stages.slice(0, -1).includes(order.status)

export function approvalMessage(stage) {
  if (stage === 1) return 'yes'
  if (stage === 2) return 'confirm again'
  throw new Error('Request a new preview.')
}

export function placementBody(preview, second) {
  if (!preview.confirmation_id || !(Date.parse(preview.expires_at) > Date.now())) {
    throw new Error('Preview expired. Review your cart again.')
  }
  const body = { confirmation_id: preview.confirmation_id }
  if (second) {
    if (!preview.requires_additional_confirmation || second.status !== 'ADDITIONAL_CONFIRMATION_REQUIRED'
      || second.total !== preview.total || second.confirmation_id !== preview.confirmation_id
      || Date.parse(second.expires_at) !== Date.parse(preview.expires_at)
      || !second.second_confirmation_id || second.second_confirmation_id === preview.confirmation_id) {
      throw new Error('Approval details changed. Request a new preview.')
    }
    body.second_confirmation_id = second.second_confirmation_id
  }
  return body
}
