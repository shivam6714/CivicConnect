import React, { useState } from 'react';
import { useNavigate, useLocation, Link } from 'react-router-dom';
import {
  Users,
  Smartphone,
  Lock,
  ArrowLeft,
  ArrowRight,
  AlertCircle,
  ShieldCheck,
} from 'lucide-react';
import { authService, isValidIndianMobile, extractTenDigitMobile } from '../services/authService';

export const CitizenLoginPage: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();

  const [mobileNumber, setMobileNumber] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const from = (location.state as { from?: { pathname?: string } })?.from?.pathname || '/citizen';

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    const digits = extractTenDigitMobile(mobileNumber);
    if (!isValidIndianMobile(digits)) {
      setError('Please enter a valid 10-digit Indian mobile number.');
      return;
    }

    if (password.length < 4) {
      setError('Password must be at least 4 characters.');
      return;
    }

    setIsLoading(true);
    try {
      await authService.loginCitizenWithPassword(digits, password, fullName);
      navigate(from, { replace: true });
      window.location.reload();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Login failed. Please try again.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-civic-bg flex flex-col justify-center py-12 px-4 sm:px-6 lg:px-8">
      <div className="sm:mx-auto sm:w-full sm:max-w-md">
        <Link
          to="/"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-civic-secondary hover:text-navy-900 mb-6 transition-colors"
        >
          <ArrowLeft className="w-4 h-4" />
          Back to CivicConnect Overview
        </Link>

        <div className="bg-white rounded-2xl shadow-sm border border-civic-border p-8 space-y-6">
          <div className="text-center space-y-2">
            <div className="w-12 h-12 rounded-xl bg-teal-50 border border-teal-200 flex items-center justify-center mx-auto text-teal-600">
              <Users className="w-6 h-6" />
            </div>
            <h1 className="text-xl font-bold text-navy-900">Citizen Portal Sign In</h1>
            <p className="text-xs text-civic-secondary">
              Sign in or create an account with your mobile number and password.
            </p>
          </div>

          {error && (
            <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 flex items-start gap-2 text-xs text-rose-700">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-semibold text-navy-900 mb-1.5">
                Mobile Number
              </label>
              <div className="relative flex items-center">
                <Smartphone className="w-4 h-4 text-gray-400 absolute left-3" />
                <input
                  type="tel"
                  value={mobileNumber}
                  onChange={(e) => setMobileNumber(e.target.value)}
                  placeholder="Enter 10-digit mobile number"
                  maxLength={10}
                  required
                  className="w-full pl-9 pr-3 py-2.5 text-sm border border-civic-border rounded-xl focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-navy-900 mb-1.5">
                Password
              </label>
              <div className="relative flex items-center">
                <Lock className="w-4 h-4 text-gray-400 absolute left-3" />
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter password (min 4 characters)"
                  required
                  className="w-full pl-9 pr-3 py-2.5 text-sm border border-civic-border rounded-xl focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-navy-900 mb-1.5">
                Full Name <span className="text-gray-400 font-normal">(Optional for new users)</span>
              </label>
              <input
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Your name"
                className="w-full px-3 py-2.5 text-sm border border-civic-border rounded-xl focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
            </div>

            <button
              type="submit"
              disabled={isLoading}
              className="w-full py-2.5 px-4 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-sm font-semibold flex items-center justify-center gap-2 transition-colors disabled:opacity-50"
            >
              <span>{isLoading ? 'Signing in...' : 'Sign In / Continue'}</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </form>

          <div className="pt-4 border-t border-civic-border flex items-center justify-center gap-1.5 text-[11px] text-civic-secondary">
            <ShieldCheck className="w-3.5 h-3.5 text-teal-600" />
            <span>Secured with scrypt password hashing & JWT sessions</span>
          </div>
        </div>
      </div>
    </div>
  );
};
