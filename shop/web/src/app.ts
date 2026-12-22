import {
  type CartItem,
  createCart,
  getProducts,
  type Product,
  placeOrder,
  ShopError,
} from "./api.js";

const MAX_QTY = 10; // the API's limit

const rupees = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  trailingZeroDisplay: "stripIfInteger",
});
const money = (paise: number) => rupees.format(paise / 100);

function element<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className = "",
  text = "",
): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  made.className = className;
  made.textContent = text;
  return made;
}

function find<T extends HTMLElement>(id: string): T {
  const found = document.getElementById(id);
  if (!found) throw new Error(`#${id} is missing from the page`);
  return found as T;
}

const boardNote = find("board-note");
const reloadButton = find<HTMLButtonElement>("reload");
const productList = find("products");
const billEmpty = find("bill-empty");
const lineList = find("lines");
const total = find("total");
const outcome = find("outcome");
const checkoutButton = find<HTMLButtonElement>("checkout");

let products: Product[] = [];
let rows: { update: () => void }[] = [];
const quantities = new Map<number, number>();
let busy = false;
// Kept after a failed checkout. Trying again with the same cart can never order it twice.
let cartId: string | undefined;

function setQuantity(product: Product, qty: number): void {
  if (qty > 0) quantities.set(product.id, qty);
  else quantities.delete(product.id);
  cartId = undefined;
  outcome.replaceChildren();
  update();
}

function productRow(product: Product): { item: HTMLLIElement; update: () => void } {
  const item = element("li", "product");
  const add = element("button", "add", "Add");
  const stepper = element("div", "stepper");
  const less = element("button", "", "−");
  const count = element("span");
  const more = element("button", "", "+");
  for (const button of [add, less, more]) button.type = "button";
  add.setAttribute("aria-label", `Add ${product.name}`);
  less.setAttribute("aria-label", `One less ${product.name}`);
  more.setAttribute("aria-label", `One more ${product.name}`);
  stepper.append(less, count, more);

  for (const [button, by] of [
    [add, 1],
    [less, -1],
    [more, 1],
  ] as const) {
    button.addEventListener("click", () => {
      const qty = (quantities.get(product.id) ?? 0) + by;
      setQuantity(product, qty);
      // Keep the keyboard focus here if the pressed button is now hidden or disabled.
      if (qty === 0) add.focus();
      else if (qty === MAX_QTY) less.focus();
      else if (button === add) more.focus();
    });
  }

  const controls = element("div");
  controls.append(add, stepper);
  item.append(
    element("span", "name", product.name),
    element("span", "price", money(product.price_paise)),
    controls,
  );
  return {
    item,
    update() {
      const qty = quantities.get(product.id) ?? 0;
      add.hidden = qty > 0;
      stepper.hidden = qty === 0;
      count.textContent = String(qty);
      add.disabled = busy;
      less.disabled = busy;
      more.disabled = busy || qty >= MAX_QTY;
    },
  };
}

/** Shows what is in the cart. After an order, the paid bill stays until something is added. */
function update(): void {
  for (const row of rows) row.update();
  checkoutButton.disabled = busy || quantities.size === 0;
  if (quantities.size === 0 && outcome.firstElementChild?.classList.contains("paid")) return;

  const chosen = products.filter((product) => quantities.has(product.id));
  const cost = (product: Product) => product.price_paise * (quantities.get(product.id) ?? 0);
  billEmpty.hidden = chosen.length > 0;
  lineList.replaceChildren(
    ...chosen.map((product) => {
      const line = element("li", "line");
      line.append(
        element("span", "", `${quantities.get(product.id)} × ${product.name}`),
        element("span", "", money(cost(product))),
      );
      return line;
    }),
  );
  total.textContent = money(chosen.reduce((sum, product) => sum + cost(product), 0));
}

function showOutcome(kind: "working" | "paid" | "failed", title: string, detail = ""): void {
  const box = element("div", `outcome ${kind}`);
  box.append(element(kind === "working" ? "span" : "strong", "", title));
  if (detail) box.append(element("p", "", detail));
  outcome.replaceChildren(box);
}

/** Disabling or hiding a button drops the keyboard focus. Put it back, unless it has moved on. */
function restoreFocus(target: HTMLElement): void {
  const active = document.activeElement;
  if (active === document.body || active === checkoutButton || active === reloadButton) {
    target.focus({ preventScroll: true });
  }
}

async function checkout(): Promise<void> {
  busy = true;
  showOutcome("working", "Placing your order…");
  checkoutButton.textContent = "Checking out…";
  update();
  try {
    const items: CartItem[] = [...quantities].map(([product_id, qty]) => ({ product_id, qty }));
    cartId ??= await createCart(items);
    const order = await placeOrder(cartId);
    cartId = undefined;
    quantities.clear();
    showOutcome("paid", "Paid", `Order ${order.order_id} for ${money(order.amount_paise)}`);
  } catch (error) {
    if (error instanceof ShopError && error.code === "cart_not_found") {
      // An earlier try got through after all, and only its answer was lost.
      cartId = undefined;
      quantities.clear();
      showOutcome("paid", "Paid", "Your earlier try went through.");
    } else if (error instanceof ShopError && error.code === "no_answer" && cartId) {
      showOutcome(
        "failed",
        "No answer from the shop",
        "Your order may have gone through. Check out again to find out. You will not be charged twice.",
      );
    } else {
      const reason = error instanceof ShopError ? error.message : "Something went wrong.";
      showOutcome("failed", "Checkout failed", `${reason} Your items are still here.`);
    }
  } finally {
    busy = false;
    checkoutButton.textContent = "Check out";
    update();
    restoreFocus(checkoutButton.disabled ? outcome : checkoutButton);
  }
}

async function loadProducts(): Promise<void> {
  boardNote.className = "";
  boardNote.textContent = "Getting the price list…";
  boardNote.hidden = false;
  reloadButton.hidden = true;
  try {
    products = await getProducts();
  } catch (error) {
    const reason = error instanceof ShopError ? error.message : "Something went wrong.";
    boardNote.className = "failed";
    boardNote.textContent = `The price list did not load. ${reason}`;
    reloadButton.hidden = false;
    return;
  }
  boardNote.hidden = true;
  const made = products.map(productRow);
  rows = made;
  productList.replaceChildren(...made.map((row) => row.item));
  update();
}

reloadButton.addEventListener("click", async () => {
  await loadProducts();
  restoreFocus(productList.querySelector("button") ?? reloadButton);
});
checkoutButton.addEventListener("click", checkout);
update();
loadProducts();
