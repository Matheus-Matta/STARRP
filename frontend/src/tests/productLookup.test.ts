import { expect, it } from "vitest";

import { withBarcode } from "@/utils/productLookup";

it("produto novo: cria a variante padrão com o código principal", () => {
  expect(withBarcode(undefined, "789")).toMatchObject([{ is_default: true, barcodes: [{ code: "789", is_primary: true }] }]);
});
it("guarda na variante padrão, sem mexer nas outras nem no preço digitado", () => {
  const rows = [{ sku: "A" }, { sku: "B", price: "10.00", is_default: true, barcodes: [{ code: "1", is_primary: true }] }];
  expect(withBarcode(rows, "789")).toEqual([{ sku: "A" }, { sku: "B", price: "10.00", is_default: true,
    barcodes: [{ code: "1", is_primary: true }, { code: "789", is_primary: false }] }]);
  expect(withBarcode(rows, "1")).toBe(rows);
});
