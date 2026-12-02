import React, { useState, useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  Wallet,
  ShieldCheck,
  AlertTriangle,
  Loader2,
  ExternalLink,
  CheckCircle2,
  LogOut,
  RefreshCw,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { useWallet } from '../../context/WalletContext';
import { authService } from '../../services/authService';
import { walletService } from '../../services/blockchain/walletService';
import { APP_CONFIG } from '../../constants';
import { Button } from '../../components/ui/Button';

export const ConnectWalletPage: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, hasVerifiedWallet, loginSession, logout } = useAuth();
  const { wallet, connectWallet } = useWallet();

  const [step, setStep] = useState<'idle' | 'connecting' | 'signing' | 'verifying' | 'done'>('idle');
  const [error, setError] = useState<string>('');
  const [metaMaskInstalled] = useState<boolean>(() => walletService.isMetaMaskInstalled());

  const destination = (location.state as { from?: { pathname: string } } | null)?.from?.pathname || '/dashboard';

  useEffect(() => {
    if (hasVerifiedWallet) {
      navigate(destination, { replace: true });
    }
  }, [hasVerifiedWallet, destination, navigate]);

  const handleConnectAndVerify = async () => {
    setError('');
    if (!metaMaskInstalled) {
      setError('MetaMask is not installed in your browser. Please install it to continue.');
      return;
    }

    try {
      setStep('connecting');
      const connectedState = await connectWallet('metamask');
      const address = connectedState.address;
      if (!address) {
        throw new Error('Could not retrieve a MetaMask wallet address.');
      }

      setStep('signing');
      const { nonce, message } = await authService.requestWalletNonce(address);
      const signature = await walletService.signMessage(message, address);

      setStep('verifying');
      const verified = await authService.verifyWalletSignature(address, signature, nonce);
      loginSession(verified.access_token, verified.user);

      setStep('done');
      navigate(destination, { replace: true });
    } catch (err: any) {
      setStep('idle');
      setError(err?.message || 'Failed to connect and verify MetaMask wallet.');
    }
  };

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <div className="min-h-screen bg-[#070D1F] text-slate-100 flex items-center justify-center px-4 py-12">
      <div className="w-full max-w-lg rounded-2xl bg-slate-900/90 border border-slate-800 shadow-2xl p-6 sm:p-8 space-y-6">
        <div className="flex items-center justify-between">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-blue-950/60 border border-blue-800/50 text-blue-300 text-xs font-semibold">
            <ShieldCheck className="w-3.5 h-3.5" />
            Mandatory Wallet Setup
          </div>
          <button
            onClick={handleLogout}
            className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200 cursor-pointer"
          >
            <LogOut className="w-3.5 h-3.5" />
            Sign out
          </button>
        </div>

        <div className="space-y-2">
          <h1 className="text-2xl font-bold text-white tracking-tight">
            Connect &amp; Verify Your MetaMask Wallet
          </h1>
          <p className="text-sm text-slate-400">
            Signed in as <span className="text-slate-200 font-medium">{user?.email}</span>. Every TokenEstate
            account must verify ownership of a MetaMask wallet before registering properties or executing
            blockchain transactions.
          </p>
        </div>

        <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 space-y-2 text-xs text-slate-300">
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Target Network</span>
            <span className="font-mono text-blue-300">
              {APP_CONFIG.network.name} (Chain ID: {APP_CONFIG.network.chainId})
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Verification Method</span>
            <span className="font-mono text-emerald-300">Nonce + EIP-191 Signature</span>
          </div>
          {wallet.isConnected && wallet.address && (
            <div className="flex items-center justify-between">
              <span className="text-slate-400">Detected MetaMask Account</span>
              <span className="font-mono text-slate-200">
                {wallet.address.slice(0, 8)}...{wallet.address.slice(-6)}
              </span>
            </div>
          )}
        </div>

        {!metaMaskInstalled && (
          <div className="p-4 rounded-xl bg-amber-950/40 border border-amber-700/50 text-amber-200 text-xs space-y-2">
            <div className="flex items-center gap-2 font-semibold">
              <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
              MetaMask Browser Extension Not Detected
            </div>
            <p className="text-amber-300/90">
              Install the official MetaMask extension for your browser, create or import a wallet, and reload
              this page to continue.
            </p>
            <a
              href="https://metamask.io/download/"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 text-amber-300 underline hover:text-amber-100 font-medium"
            >
              Download MetaMask <ExternalLink className="w-3.5 h-3.5" />
            </a>
          </div>
        )}

        {error && (
          <div className="p-3.5 rounded-xl bg-red-950/50 border border-red-800/60 text-red-200 text-xs flex items-start gap-2.5">
            <AlertTriangle className="w-4 h-4 text-red-400 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <div className="space-y-3">
          <Button
            variant="primary"
            className="w-full py-3 bg-blue-600 hover:bg-blue-500 text-white font-semibold"
            onClick={handleConnectAndVerify}
            disabled={!metaMaskInstalled || step === 'connecting' || step === 'signing' || step === 'verifying'}
            leftIcon={
              step === 'connecting' || step === 'signing' || step === 'verifying' ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : step === 'done' ? (
                <CheckCircle2 className="w-4 h-4" />
              ) : (
                <Wallet className="w-4 h-4" />
              )
            }
          >
            {step === 'connecting'
              ? 'Connecting MetaMask...'
              : step === 'signing'
              ? 'Waiting for MetaMask Signature...'
              : step === 'verifying'
              ? 'Verifying Ownership with Backend...'
              : step === 'done'
              ? 'Wallet Verified!'
              : error
              ? 'Retry MetaMask Connection'
              : 'Connect MetaMask Wallet'}
          </Button>

          {!metaMaskInstalled && (
            <Button
              variant="outline"
              className="w-full border-slate-700 text-slate-200 hover:bg-slate-800"
              onClick={() => window.location.reload()}
              leftIcon={<RefreshCw className="w-4 h-4" />}
            >
              I Installed MetaMask — Reload Page
            </Button>
          )}
        </div>
      </div>
    </div>
  );
};
