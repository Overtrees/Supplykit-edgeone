import { describe, expect, it } from 'vitest'
import { EXPIRY_BATCH_REQUIRED, missingRequired } from '../pages/cleansing/fields'

const base = {
  sku: { target: 'sku' },
  quantity: { target: 'quantity' },
  inbound_date: { target: 'inbound_date' },
  warehouse: { target: 'warehouse' },
  warehouse_type: { target: 'warehouse_type' },
}

describe('expiry mapping linkage', () => {
  it('no expiry SKU: batch column stays optional', () => {
    expect(missingRequired('inbound', base)).toEqual([])
  })
  it('expiry SKU present: exp_date becomes required and blocks', () => {
    expect(missingRequired('inbound', base, EXPIRY_BATCH_REQUIRED)).toEqual(['exp_date'])
    expect(
      missingRequired('inbound', { ...base, exp: { target: 'exp_date' } }, EXPIRY_BATCH_REQUIRED),
    ).toEqual([])
  })
})
