package shop

import (
	"net/http"
	pay "example.com/shop/payments"
)

// Server answers requests.
type Server struct{ store *Store }

type Store interface{ Get(id string) string }

// Handle answers one request.
func (s *Server) Handle(w http.ResponseWriter) {
	s.log("x")
	pay.Charge(1)
	NewServer()
}

func (s *Server) log(text string) {}

func NewServer() *Server { return &Server{} }
