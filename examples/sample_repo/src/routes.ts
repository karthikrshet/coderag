import express from "express";
import { AuthService } from "./auth";

/** Registers all authentication-related API routes. */
export function registerAuthRoutes(app: express.Express, auth: AuthService) {
  app.post("/login", (req, res) => {
    const token = auth.issueToken(req.body.userId);
    res.json({ token });
  });

  app.get("/me", (req, res) => {
    const userId = auth.verifyToken(req.headers.authorization);
    res.json({ userId });
  });
}

export class AuthService {
  constructor(private secretKey: string) {}

  issueToken(userId: string): string {
    return `${userId}.signed`;
  }

  verifyToken(token: string): string {
    return token.split(".")[0];
  }
}
