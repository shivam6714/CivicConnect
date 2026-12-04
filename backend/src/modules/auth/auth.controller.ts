import type { Request, Response, NextFunction } from 'express';
import {
  requestOtpSchema,
  verifyOtpSchema,
  adminLoginSchema,
  citizenPasswordLoginSchema,
} from './auth.types.js';
import { authService } from './auth.service.js';

export async function requestOtpController(
  req: Request,
  res: Response,
  next: NextFunction
): Promise<void> {
  try {
    const validatedInput = requestOtpSchema.parse(req.body);
    const result = await authService.requestOtp(validatedInput.phoneNumber);
    res.status(200).json(result);
  } catch (error) {
    next(error);
  }
}

export async function verifyOtpController(
  req: Request,
  res: Response,
  next: NextFunction
): Promise<void> {
  try {
    const validatedInput = verifyOtpSchema.parse(req.body);
    const result = await authService.verifyOtp(validatedInput);
    res.status(200).json(result);
  } catch (error) {
    next(error);
  }
}

export async function adminLoginController(
  req: Request,
  res: Response,
  next: NextFunction
): Promise<void> {
  try {
    const validatedInput = adminLoginSchema.parse(req.body);
    const result = await authService.adminLogin(validatedInput);
    res.status(200).json(result);
  } catch (error) {
    next(error);
  }
}

export async function citizenPasswordLoginController(
  req: Request,
  res: Response,
  next: NextFunction
): Promise<void> {
  try {
    const validatedInput = citizenPasswordLoginSchema.parse(req.body);
    const result = await authService.citizenPasswordLogin(validatedInput);
    res.status(200).json(result);
  } catch (error) {
    next(error);
  }
}
