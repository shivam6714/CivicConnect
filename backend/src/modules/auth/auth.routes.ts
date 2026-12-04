import { Router } from 'express';
import { adminLoginController, citizenPasswordLoginController } from './auth.controller.js';

export const authRouter = Router();

// POST /api/auth/admin-login
authRouter.post('/admin-login', adminLoginController);

// POST /api/auth/citizen-login
authRouter.post('/citizen-login', citizenPasswordLoginController);
