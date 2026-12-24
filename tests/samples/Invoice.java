package shop;

import shop.money.Money;

/** An invoice. */
public class Invoice extends Document implements Printable {
    private final Printer printer;

    public Invoice(Printer printer) { this.printer = printer; }

    /** Prints it. */
    public void print() { printer.send(render()); new Money(1).add(2); }

    private String render() { return ""; }

    interface Sink { void send(String text); }
}
