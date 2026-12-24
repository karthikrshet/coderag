package bank

import bank.money.Money

/** A bank. */
class Bank(name: String) extends Institution with Audited {
  def open(id: Int): Account = { check(id); new Account(id) }
  private def check(id: Int): Boolean = true
}

object Bank { def apply(): Bank = new Bank("a") }
trait Audited { def audit(): Unit }
