import React from 'react';
import { useWallet } from '../../context/WalletContext';
import { APP_CONFIG } from '../../constants';

export const NetworkBadge: React.FC<{ className?: string }> = ({ className = '' }) => {
  const { wallet, switchNetwork } = useWallet();

  const expectedNetwork = APP_CONFIG.network.chainId === 31337 ? 'localhost' : 'polygon-amoy';
  const isTargetNetwork = wallet.network === expectedNetwork;

  return (
    <div className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-medium border transition-all ${
      isTargetNetwork 
        ? 'bg-gradient-to-r from-purple-950/80 to-indigo-950/80 text-purple-200 border-purple-500/40 shadow-[0_0_12px_rgba(168,85,247,0.15)]' 
        : 'bg-amber-950/80 text-amber-200 border-amber-800/80'
    } ${className}`}>
      <span className="relative flex h-2 w-2">
        <span className={`animate-ping absolute inline-flex h-full w-full rounded-full opacity-75 ${isTargetNetwork ? 'bg-purple-400' : 'bg-amber-400'}`} />
        <span className={`relative inline-flex rounded-full h-2 w-2 ${isTargetNetwork ? 'bg-purple-400' : 'bg-amber-400'}`} />
      </span>
      <span className="font-semibold font-mono text-[11px] tracking-wide whitespace-nowrap">
        {isTargetNetwork ? APP_CONFIG.network.name : 'Wrong Network'}
      </span>
      {!isTargetNetwork && (
        <button
          onClick={() => switchNetwork(expectedNetwork)}
          className="ml-1 text-[11px] underline font-semibold text-amber-300 hover:text-white cursor-pointer"
        >
          Switch
        </button>
      )}
    </div>
  );
};
