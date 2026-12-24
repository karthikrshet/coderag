<?php
namespace App\Mail;

use App\Money\Price;

/** Sends mail. */
class Mailer extends Base implements Sender
{
    public function send(string $to): bool
    {
        $this->log($to);
        Price::of(1);
        return deliver(new Message($to));
    }

    private function log($text) {}
}

interface Sender { public function send(string $to): bool; }
trait Logs { function write() {} }
function deliver($message) { return true; }
