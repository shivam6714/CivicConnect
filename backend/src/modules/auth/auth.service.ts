import nodeCrypto from 'node:crypto';
import { config } from '../../config/index.js';
import { UserModel } from './user.model.js';
import { generateAuthToken } from './jwt.utils.js';
import { UnauthorizedError } from '../../errors/appError.js';
import type {
  AdminLoginInput,
  CitizenPasswordLoginInput,
  VerifyOtpResponse,
} from './auth.types.js';

export class AuthService {
  /**
   * Authenticates an administrator using username/email and password.
   * Preserves existing admin login behavior.
   */
  async adminLogin(input: AdminLoginInput): Promise<VerifyOtpResponse> {
    const envAdminUsername = process.env.ADMIN_USERNAME?.trim();
    const envAdminPassword = process.env.ADMIN_PASSWORD;

    if (config.nodeEnv === 'production' && (!envAdminUsername || !envAdminPassword)) {
      throw new Error(
        'Configuration Error: ADMIN_USERNAME and ADMIN_PASSWORD must be configured in production.'
      );
    }

    const adminUsername = (envAdminUsername || 'admin@jmc.gov.in').toLowerCase();
    const adminPassword = envAdminPassword || 'admin123';

    if (
      input.adminId.trim().toLowerCase() !== adminUsername ||
      input.password !== adminPassword
    ) {
      throw new UnauthorizedError('Invalid administrator credentials.');
    }

    let adminUser = await UserModel.findOne({ role: 'admin' });
    if (!adminUser) {
      adminUser = await UserModel.create({
        phoneNumber: '9999999999',
        fullName: 'JMC City Administrator',
        wardNumber: 1,
        role: 'admin',
        isPhoneVerified: true,
        lastLoginAt: new Date(),
      });
    } else {
      adminUser.lastLoginAt = new Date();
      await adminUser.save();
    }

    const token = generateAuthToken(adminUser);

    return {
      success: true,
      message: 'Administrator authenticated successfully.',
      token,
      user: adminUser,
    };
  }

  /**
   * Citizen login/registration with mobile number + password.
   * Uses scryptSync + timingSafeEqual for password hashing/verification.
   */
  async citizenPasswordLogin(input: CitizenPasswordLoginInput) {
    const normalizedPhone = input.phoneNumber.replace(/\D/g, '').slice(-10);
    const loginTime = new Date();

    const hashPassword = (password: string, salt: string) =>
      `${salt}:${nodeCrypto.scryptSync(password, salt, 64).toString('hex')}`;

    const verifyPassword = (password: string, stored: string) => {
      const [salt, keyHex] = stored.split(':');
      if (!salt || !keyHex) return false;
      const derived = nodeCrypto.scryptSync(password, salt, 64);
      const keyBuf = Buffer.from(keyHex, 'hex');
      return derived.length === keyBuf.length && nodeCrypto.timingSafeEqual(derived, keyBuf);
    };

    let user = await UserModel.findOne({ phoneNumber: normalizedPhone });

    if (!user) {
      const salt = nodeCrypto.randomBytes(16).toString('hex');
      user = await UserModel.create({
        phoneNumber: normalizedPhone,
        fullName: input.fullName || undefined,
        role: 'citizen',
        isPhoneVerified: true,
        passwordHash: hashPassword(input.password, salt),
        lastLoginAt: loginTime,
      });
    } else if (!user.passwordHash) {
      throw new UnauthorizedError(
        'This account does not have a password configured. Please contact support or reset your account before signing in.'
      );
    } else {
      if (!verifyPassword(input.password, user.passwordHash)) {
        throw new UnauthorizedError('Invalid mobile number or password.');
      }
      user.lastLoginAt = loginTime;
      await user.save();
    }

    const token = generateAuthToken(user);

    return {
      success: true,
      message: 'Citizen authenticated successfully.',
      token,
      user,
    };
  }
}

export const authService = new AuthService();
