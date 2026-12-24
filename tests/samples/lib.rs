use crate::money::Money;

/// A bank account.
pub struct Account { balance: Money }

pub trait Ledger { fn post(&self); }

pub enum Kind { Open, Closed }

impl Ledger for Account {
    /// Writes the entry.
    fn post(&self) { self.check(); audit::log("x"); println!("x"); }
}

impl Account {
    fn check(&self) -> bool { helper() }
}

fn helper() -> bool { true }
