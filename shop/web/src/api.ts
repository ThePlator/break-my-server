export interface Product {
  id: number;
  name: string;
  price_paise: number;
}

export interface CartItem {
  product_id: number;
  qty: number;
}

export interface Order {
  order_id: number;
  amount_paise: number;
}

/** A failure with a message that is safe to show to a customer. */
export class ShopError extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

// The API answers within 3 s, so this only ends requests that got lost on the way.
const GIVE_UP_MS = 8000;

/** Paths are relative to the page, which may live under a prefix. */
async function request<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  let reply: unknown;
  try {
    response = await fetch(path, {
      signal: AbortSignal.timeout(GIVE_UP_MS),
      ...(body !== undefined && {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    });
    reply = await response.json();
  } catch {
    throw new ShopError("no_answer", "The shop did not answer.");
  }
  if (!response.ok) {
    const error = (reply as { error?: { code?: string; message?: string } } | null)?.error;
    throw new ShopError(error?.code ?? "unknown", error?.message ?? "The shop did not answer.");
  }
  return reply as T;
}

export const getProducts = () => request<Product[]>("products");

export const createCart = async (items: CartItem[]) =>
  (await request<{ cart_id: string }>("carts", { items })).cart_id;

export const placeOrder = (cartId: string) => request<Order>("checkout", { cart_id: cartId });
