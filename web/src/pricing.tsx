export const priceLabel = (price: number = 0) => price > 0 ? `${price.toLocaleString('uz-UZ')} so‘m` : 'Bepul';

export function PricingFields({ price, change }: { price: number; change(price: number): void }) {
  return <div className="publication-fields">
    <label className="field">Test narxi<select value={price === 0 ? 'free' : 'paid'} onChange={event => change(event.target.value === 'free' ? 0 : 5000)}><option value="free">Bepul</option><option value="paid">Pullik</option></select></label>
    {price !== 0 && <label className="field">Narx (so‘m)<input type="number" inputMode="numeric" min={1} max={100000000} step={1} value={Number.isFinite(price) ? price : ''} required onChange={event => change(event.target.value === '' ? NaN : Number(event.target.value))} placeholder="Masalan, 5000" /><span className="field-hint">Bir martalik to‘lov. Buyurtma ochilgach narxni o‘zgartirib bo‘lmaydi.</span></label>}
  </div>;
}
