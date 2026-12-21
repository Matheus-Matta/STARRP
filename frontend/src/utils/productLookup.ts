type Barcode = { code: string; is_primary: boolean };
type Variant = Record<string, unknown> & { is_default?: boolean; barcodes?: Barcode[] };

/** As variantes do formulário com o código lido na padrão (sem repetir; o 1º código vira o principal). */
export function withBarcode(variants: unknown, code: string): Variant[] {
  const rows = Array.isArray(variants) && variants.length ? (variants as Variant[])
    : [{ sku: "", price: null, promotional_price: null, is_default: true, is_active: true, barcodes: [], volumes: [] } as Variant];
  if (rows.some((row) => row.barcodes?.some((b) => b.code === code))) return rows;
  const main = Math.max(0, rows.findIndex((row) => row.is_default));
  return rows.map((row, index) => (index !== main ? row
    : { ...row, barcodes: [...(row.barcodes ?? []), { code, is_primary: !row.barcodes?.length }] }));
}
