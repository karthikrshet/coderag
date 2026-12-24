import { Money } from "./money";
import api, { post as send } from "../api";

/** What the customer wants to buy. */
export interface Cart { items: string[] }
export type Id = string;
export enum Status { Open, Paid }

export class CartService extends BaseService implements Closeable {
  constructor(private store: Store) { super(); }
  // Adds one item.
  add(id: Id): void { this.store.put(id); this.notify(id); }
  notify(id: Id) { send(id); }
}

export const total = (cart: Cart) => cart.items.map(price).length;
export default function price(id: Id): number { return new Money(id).value; }
