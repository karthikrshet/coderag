using Shop.Money;

namespace Shop {
    /// <summary>The basket.</summary>
    public class Basket : Entity, IBasket {
        public decimal Total => Sum();
        public Basket() { Reset(); }
        public decimal Sum() { return new Price(1).Value; }
        private void Reset() { this.Clear(); store.Save(this); }
    }
    public interface IBasket { decimal Sum(); }
    public record Line(string Id);
}
