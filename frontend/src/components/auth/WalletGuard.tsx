import React from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';

interface WalletGuardProps {
  children: React.ReactNode;
}

/**
 * Enforces mandatory MetaMask wallet verification before accessing
 * authenticated application features or blockchain operations.
 */
export const WalletGuard: React.FC<WalletGuardProps> = ({ children }) => {
  const { hasVerifiedWallet, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return null;
  }

  if (!hasVerifiedWallet) {
    return <Navigate to="/connect-wallet" state={{ from: location }} replace />;
  }

  return <>{children}</>;
};
