import { useCart } from "./cart";
export function Total() { const cart = useCart(); return <Price value={cart.total} />; }
const Price = ({ value }) => <b>{format(value)}</b>;
