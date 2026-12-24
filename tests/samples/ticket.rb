require_relative "money"

module Shop
  # A ticket for a show.
  class Ticket < Base
    def initialize(price)
      @price = price
    end

    def sell(buyer)
      charge(buyer)
      Mailer.deliver(buyer)
    end

    def self.find(id)
      new(id)
    end

    def charge(buyer); end
  end
end
