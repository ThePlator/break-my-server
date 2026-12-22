import {
  type CartItem,
  createCart,
  getProducts,
  type Product,
  placeOrder,
  ShopError,
} from "./api.js";
import { isKind, kindNames, picture } from "./goods.js";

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

const shop = find("shop");
const tools = find("tools");
const search = find<HTMLInputElement>("search");
const kinds = find("kinds");
const noMatch = find("no-match");
const showAllButton = find<HTMLButtonElement>("show-all");
const boardNote = find("board-note");
const reloadButton = find<HTMLButtonElement>("reload");
const productList = find("products");
const bill = find("bill");
const billTitle = find("bill-title");
const clearButton = find<HTMLButtonElement>("clear");
const unfoldButton = find<HTMLButtonElement>("unfold");
const suggestButton = find<HTMLButtonElement>("suggest");
const earlier = find("earlier");
const orderList = find("orders");
const count = find("count");
const billEmpty = find("bill-empty");
const lineList = find("lines");
const total = find("total");
const outcome = find("outcome");
const checkoutButton = find<HTMLButtonElement>("checkout");

interface Row {
  product: Product;
  item: HTMLLIElement;
  update: () => void;
}
interface Line {
  item: HTMLLIElement;
  update: (qty: number) => void;
}

let products: Product[] = [];
let rows: Row[] = [];
let kind: string | undefined; // the chosen shelf, or everything
const quantities = new Map<number, number>();
const lines = new Map<number, Line>();
let lastOrder: [number, number][] = [];
let busy = false;
let paid = false; // the bill on show is already paid
// Kept after a failed checkout. Trying again with the same cart can never order it twice.
let cartId: string | undefined;

/** Any change makes a new bill: a new cart, and no result from the one before. */
function billChanged(): void {
  paid = false;
  cartId = undefined;
  outcome.replaceChildren();
  update();
}

function setQuantity(product: Product, qty: number): void {
  if (qty > 0) quantities.set(product.id, qty);
  else quantities.delete(product.id);
  billChanged();
}

const calm = matchMedia("(prefers-reduced-motion: reduce)");

/** The product hops from its shelf to the bill, so it is clear where it went. */
function flyToBill(from: Element, id: number): void {
  if (calm.matches) return;
  const start = from.getBoundingClientRect();
  const end = (billTitle.offsetParent ? billTitle : count).getBoundingClientRect();
  const flying = picture(id);
  flying.classList.add("flying");
  flying.style.left = `${start.left}px`;
  flying.style.top = `${start.top}px`;
  flying.style.width = `${start.width}px`;
  flying.style.height = `${start.height}px`;
  document.body.append(flying);
  const x = end.left + end.width / 2 - start.left - start.width / 2;
  const y = end.top + end.height / 2 - start.top - start.height / 2;
  flying.animate(
    [
      { transform: "none" },
      { transform: `translate(${x * 0.45}px, ${Math.min(y, 0) - 60}px) scale(0.8)`, offset: 0.45 },
      { transform: `translate(${x}px, ${y}px) scale(0.2)`, opacity: 0.6 },
    ],
    { duration: 480, easing: "ease-in-out" },
  ).onfinish = () => flying.remove();
}

function productRow(product: Product): Row {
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
  const drawing = picture(product.id);
  const badge = element("span", "badge");
  badge.setAttribute("aria-hidden", "true"); // the stepper says the same
  const shelf = element("div", "shelf");
  shelf.append(drawing, badge);
  // A shortcut for the mouse or a finger. The buttons below do the same for everyone.
  shelf.addEventListener("click", () => {
    const qty = quantities.get(product.id) ?? 0;
    if (busy || qty >= MAX_QTY) return;
    setQuantity(product, qty + 1);
    flyToBill(drawing, product.id);
  });

  for (const [button, by] of [
    [add, 1],
    [less, -1],
    [more, 1],
  ] as const) {
    button.addEventListener("click", () => {
      const qty = (quantities.get(product.id) ?? 0) + by;
      setQuantity(product, qty);
      if (by > 0) flyToBill(drawing, product.id);
      // Keep the keyboard focus here if the pressed button is now hidden or disabled.
      if (qty === 0) add.focus();
      else if (qty === MAX_QTY) less.focus();
      else if (button === add) more.focus();
    });
  }

  const controls = element("div", "controls");
  controls.append(add, stepper);
  item.append(
    shelf,
    element("span", "price", money(product.price_paise)),
    element("span", "name", product.name),
    controls,
  );
  return {
    product,
    item,
    update() {
      const qty = quantities.get(product.id) ?? 0;
      add.hidden = qty > 0;
      stepper.hidden = qty === 0;
      count.textContent = String(qty);
      badge.hidden = qty === 0;
      badge.textContent = String(qty);
      shelf.classList.toggle("full", busy || qty >= MAX_QTY);
      add.disabled = busy;
      less.disabled = busy;
      more.disabled = busy || qty >= MAX_QTY;
    },
  };
}

function billLine(product: Product): Line {
  const item = element("li", "line");
  const name = element("span", "line-name");
  const cost = element("span", "line-cost");
  const remove = element("button", "remove", "×");
  remove.type = "button";
  remove.setAttribute("aria-label", `Remove ${product.name}`);
  remove.addEventListener("click", () => {
    const next = item.nextElementSibling ?? item.previousElementSibling;
    setQuantity(product, 0);
    (next?.querySelector("button") ?? suggestButton).focus();
  });
  item.append(picture(product.id), name, cost, remove);
  return {
    item,
    update(qty) {
      name.textContent = `${qty} × ${product.name}`;
      cost.textContent = money(product.price_paise * qty);
      remove.disabled = busy;
      remove.hidden = paid;
    },
  };
}

/** Shows what is in the cart. After an order, the paid bill stays until something is added. */
function update(): void {
  const empty = quantities.size === 0;
  for (const row of rows) row.update();
  checkoutButton.disabled = busy || empty;
  clearButton.hidden = empty;
  clearButton.disabled = busy;
  suggestButton.hidden = !empty || products.length === 0;
  suggestButton.textContent = lastOrder.length ? "Same again" : "Pick three for me";
  if (paid) {
    for (const button of lineList.querySelectorAll("button")) button.hidden = true;
    return;
  }

  for (const [id, line] of lines) {
    if (quantities.has(id)) continue;
    line.item.remove();
    lines.delete(id);
  }
  let cost = 0;
  let pieces = 0;
  for (const [id, qty] of quantities) {
    const product = products.find((one) => one.id === id);
    if (!product) continue;
    let line = lines.get(id);
    if (!line) {
      line = billLine(product);
      lines.set(id, line);
      lineList.append(line.item);
    }
    line.update(qty);
    cost += product.price_paise * qty;
    pieces += qty;
  }
  billEmpty.hidden = !empty || products.length === 0;
  unfoldButton.hidden = empty;
  if (empty) unfold(false);
  count.textContent = empty ? "Total" : `Total for ${pieces} ${pieces === 1 ? "item" : "items"}`;
  total.textContent = money(cost);
}

/** On a phone the bill is folded to its total, to leave room for the shelves. */
function unfold(open: boolean): void {
  bill.classList.toggle("open", open);
  unfoldButton.setAttribute("aria-expanded", String(open));
  unfoldButton.textContent = open ? "Hide bill" : "See bill";
}

/** Fills an empty bill with the last order, or with three different products. */
function suggest(): void {
  const left = [...products];
  const picks: [number, number][] = [];
  while (picks.length < 3 && left.length > 0) {
    const [pick] = left.splice(Math.floor(Math.random() * left.length), 1);
    if (pick) picks.push([pick.id, 1]);
  }
  // The paid bill is still on show. Start again from an empty one.
  for (const [id, qty] of lastOrder.length ? lastOrder : picks) quantities.set(id, qty);
  billChanged();
  checkoutButton.focus({ preventScroll: true });
}

function settle(order: string, detail: string, amount = ""): void {
  lastOrder = [...quantities];
  quantities.clear();
  cartId = undefined;
  paid = true;
  const entry = element("li");
  entry.append(element("span", "", order), element("span", "", amount));
  orderList.prepend(entry);
  while (orderList.children.length > 5) orderList.lastElementChild?.remove();
  earlier.hidden = false;
  showOutcome("paid", "Paid", detail);
}

/** Shows the products that match the search and the chosen shelf. */
function filter(): void {
  const words = search.value.trim().toLowerCase();
  let found = 0;
  for (const { product, item } of rows) {
    const match = product.name.toLowerCase().includes(words) && (!kind || isKind(product.id, kind));
    item.hidden = !match;
    if (match) found += 1;
  }
  for (const button of kinds.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.kind === (kind ?? "")));
  }
  showAllButton.hidden = found > 0 || rows.length === 0;
  noMatch.textContent = showAllButton.hidden
    ? ""
    : `Nothing called “${search.value.trim()}” ${kind ? "on this shelf" : "in the shop"}.`;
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
  unfold(false); // on a phone this makes room for the result
  showOutcome("working", "Placing your order…");
  checkoutButton.textContent = "Checking out…";
  update();
  try {
    const items: CartItem[] = [...quantities].map(([product_id, qty]) => ({ product_id, qty }));
    cartId ??= await createCart(items);
    const order = await placeOrder(cartId);
    const name = `Order ${order.order_id}`;
    const amount = money(order.amount_paise);
    settle(name, `${name} for ${amount}`, amount);
  } catch (error) {
    if (error instanceof ShopError && error.code === "cart_not_found") {
      // An earlier try got through after all, and only its answer was lost.
      settle("Order from an earlier try", "Your earlier try went through.");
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
  shop.classList.remove("open");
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
  rows = products.map(productRow);
  productList.replaceChildren(...rows.map((row) => row.item));
  tools.hidden = false;
  boardNote.textContent = "";
  shop.classList.add("open");
  filter();
  update();
}

reloadButton.addEventListener("click", async () => {
  await loadProducts();
  restoreFocus(productList.querySelector("button") ?? reloadButton);
});
for (const name of ["", ...kindNames]) {
  const button = element("button", "kind", name || "Everything");
  button.type = "button";
  button.dataset.kind = name;
  button.addEventListener("click", () => {
    kind = name || undefined;
    filter();
  });
  kinds.append(button);
}
search.addEventListener("input", filter);
showAllButton.addEventListener("click", () => {
  search.value = "";
  kind = undefined;
  filter();
  search.focus();
});
clearButton.addEventListener("click", () => {
  quantities.clear();
  billChanged();
  suggestButton.focus();
});
unfoldButton.addEventListener("click", () => unfold(!bill.classList.contains("open")));
suggestButton.addEventListener("click", suggest);
checkoutButton.addEventListener("click", checkout);
update();
loadProducts();
