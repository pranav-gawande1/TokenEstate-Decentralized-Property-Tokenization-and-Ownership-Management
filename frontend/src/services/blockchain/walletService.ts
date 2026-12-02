import { BrowserProvider, Contract, getAddress, keccak256, toUtf8Bytes } from 'ethers';
import { APP_CONFIG } from '../../constants';
import type { UserRole, WalletState, Web3Network } from '../../types/index';

const PROPERTY_REGISTRY_ABI = [
  'function REGISTRAR_ROLE() view returns (bytes32)',
  'function hasRole(bytes32 role, address account) view returns (bool)',
  'function registerProperty(bytes32 propertyId, address owner, bytes32 metadataHash) external',
];

function mapChainIdToNetwork(chainId: number): Web3Network {
  if (chainId === 31337) return 'localhost';
  if (chainId === 80002) return 'polygon-amoy';
  if (chainId === 137) return 'polygon-mainnet';
  if (chainId === 1) return 'ethereum';
  return 'unsupported';
}

class WalletService {
  private state: WalletState = {
    isConnected: false,
    address: null,
    network: mapChainIdToNetwork(APP_CONFIG.network.chainId),
    balanceMatic: '0.0000',
    isConnecting: false,
    error: null,
  };

  private currentRole: UserRole = 'owner';
  private listeners: Array<(state: WalletState, role: UserRole) => void> = [];

  constructor() {
    if (typeof window !== 'undefined' && (window as any).ethereum) {
      const eth = (window as any).ethereum;
      eth.on('accountsChanged', (accounts: string[]) => {
        if (!accounts || accounts.length === 0) {
          this.disconnectWallet();
        } else {
          try {
            this.state.address = getAddress(accounts[0]);
            this.state.isConnected = true;
            this.state.error = null;
            this.notify();
            void this.updateMetaMaskBalance(this.state.address);
          } catch {
            this.disconnectWallet();
          }
        }
      });

      eth.on('chainChanged', (chainIdHex: string) => {
        const chainId = parseInt(chainIdHex, 16);
        this.state.network = mapChainIdToNetwork(chainId);
        this.notify();
      });

      void this.syncConnectedAccount();
    }
  }

  public isMetaMaskInstalled(): boolean {
    return typeof window !== 'undefined' && Boolean((window as any).ethereum);
  }

  public async syncConnectedAccount(): Promise<void> {
    if (!this.isMetaMaskInstalled()) return;
    try {
      const eth = (window as any).ethereum;
      const accounts: string[] = await eth.request({ method: 'eth_accounts' });
      const chainIdHex: string = await eth.request({ method: 'eth_chainId' });
      const chainId = parseInt(chainIdHex, 16);

      if (accounts && accounts.length > 0) {
        const checksumAddress = getAddress(accounts[0]);
        this.state = {
          isConnected: true,
          address: checksumAddress,
          network: mapChainIdToNetwork(chainId),
          balanceMatic: this.state.balanceMatic,
          isConnecting: false,
          error: null,
        };
        this.notify();
        await this.updateMetaMaskBalance(checksumAddress);
      }
    } catch {
      // Silent fail on initial passive check
    }
  }

  public getState(): WalletState {
    return { ...this.state };
  }

  public getCurrentRole(): UserRole {
    return this.currentRole;
  }

  public subscribe(listener: (state: WalletState, role: UserRole) => void): () => void {
    this.listeners.push(listener);
    listener(this.getState(), this.currentRole);
    return () => {
      this.listeners = this.listeners.filter(l => l !== listener);
    };
  }

  private notify() {
    this.listeners.forEach(l => l(this.getState(), this.currentRole));
  }

  private async updateMetaMaskBalance(address: string) {
    try {
      const eth = (window as any).ethereum;
      if (!eth) return;
      const balanceHex = await eth.request({
        method: 'eth_getBalance',
        params: [address, 'latest'],
      });
      const balanceWei = BigInt(balanceHex);
      const balanceVal = (Number(balanceWei) / 1e18).toFixed(4);
      this.state.balanceMatic = balanceVal;
      this.notify();
    } catch (err) {
      console.warn('Failed to fetch balance from MetaMask:', err);
    }
  }

  public async ensureTargetNetwork(): Promise<void> {
    if (!this.isMetaMaskInstalled()) {
      throw new Error('MetaMask is not installed. Please install the MetaMask browser extension.');
    }
    const eth = (window as any).ethereum;
    const targetChainId = APP_CONFIG.network.chainId;
    const targetHex = `0x${targetChainId.toString(16)}`;
    const currentHex: string = await eth.request({ method: 'eth_chainId' });
    if (parseInt(currentHex, 16) === targetChainId) {
      this.state.network = mapChainIdToNetwork(targetChainId);
      this.notify();
      return;
    }

    try {
      await eth.request({
        method: 'wallet_switchEthereumChain',
        params: [{ chainId: targetHex }],
      });
      this.state.network = mapChainIdToNetwork(targetChainId);
      this.notify();
    } catch (switchError: any) {
      if (switchError?.code === 4902) {
        await eth.request({
          method: 'wallet_addEthereumChain',
          params: [
            {
              chainId: targetHex,
              chainName: APP_CONFIG.network.name,
              rpcUrls: [APP_CONFIG.network.rpcUrl],
              nativeCurrency: {
                name: targetChainId === 31337 ? 'ETH' : 'POL',
                symbol: targetChainId === 31337 ? 'ETH' : 'POL',
                decimals: 18,
              },
              blockExplorerUrls: targetChainId === 31337 ? undefined : [APP_CONFIG.network.explorerUrl],
            },
          ],
        });
        this.state.network = mapChainIdToNetwork(targetChainId);
        this.notify();
      } else if (switchError?.code === 4001) {
        throw new Error(`Network switch to ${APP_CONFIG.network.name} was rejected in MetaMask.`);
      } else {
        throw new Error(`Please switch MetaMask to ${APP_CONFIG.network.name} (Chain ID ${targetChainId}).`);
      }
    }
  }

  public async connectWallet(_providerType: 'metamask' | 'demo' = 'metamask'): Promise<WalletState> {
    this.state.isConnecting = true;
    this.state.error = null;
    this.notify();

    if (!this.isMetaMaskInstalled()) {
      this.state.isConnecting = false;
      this.state.error = 'MetaMask extension not found in browser.';
      this.notify();
      throw new Error('MetaMask is not installed. Please install the MetaMask browser extension.');
    }

    const eth = (window as any).ethereum;
    try {
      const accounts: string[] = await eth.request({ method: 'eth_requestAccounts' });
      if (!accounts || accounts.length === 0) {
        throw new Error('No accounts selected in MetaMask.');
      }

      const userAddress = getAddress(accounts[0]);
      await this.ensureTargetNetwork();

      this.state = {
        isConnected: true,
        address: userAddress,
        network: mapChainIdToNetwork(APP_CONFIG.network.chainId),
        balanceMatic: '0.0000',
        isConnecting: false,
        error: null,
      };
      this.notify();

      await this.updateMetaMaskBalance(userAddress);
      return this.getState();
    } catch (err: any) {
      this.state.isConnecting = false;
      const message =
        err?.code === 4001
          ? 'MetaMask connection request was rejected by the user.'
          : err?.code === -32002
          ? 'MetaMask connection request is already pending. Please open MetaMask.'
          : err?.message || 'MetaMask connection failed.';
      this.state.error = message;
      this.notify();
      throw new Error(message);
    }
  }

  public disconnectWallet() {
    this.state = {
      isConnected: false,
      address: null,
      network: mapChainIdToNetwork(APP_CONFIG.network.chainId),
      balanceMatic: '0.0000',
      isConnecting: false,
      error: null,
    };
    this.notify();
  }

  public switchRole(newRole: UserRole) {
    this.currentRole = newRole;
    this.notify();
  }

  public async switchNetwork(_targetNetwork: Web3Network = 'localhost'): Promise<boolean> {
    this.state.isConnecting = true;
    this.notify();
    try {
      await this.ensureTargetNetwork();
      return true;
    } finally {
      this.state.isConnecting = false;
      this.notify();
    }
  }

  public async signMessage(message: string, expectedAddress?: string): Promise<string> {
    if (!this.isMetaMaskInstalled()) {
      throw new Error('MetaMask is not installed.');
    }
    const eth = (window as any).ethereum;
    const signerAddress = expectedAddress || this.state.address;
    if (!signerAddress) {
      throw new Error('No MetaMask account connected.');
    }
    try {
      const provider = new BrowserProvider(eth);
      const signer = await provider.getSigner(signerAddress);
      return await signer.signMessage(message);
    } catch (err: any) {
      if (err?.code === 4001 || err?.code === 'ACTION_REJECTED') {
        throw new Error('Signature request was rejected in MetaMask.');
      }
      throw new Error(err?.shortMessage || err?.message || 'MetaMask signature failed.');
    }
  }

  public async canSubmitDirectlyOnChain(contractAddress: string, walletAddress: string): Promise<boolean> {
    if (!this.isMetaMaskInstalled()) return false;
    try {
      const provider = new BrowserProvider((window as any).ethereum);
      const contract = new Contract(contractAddress, PROPERTY_REGISTRY_ABI, provider);
      const registrarRole = await contract.REGISTRAR_ROLE();
      return await contract.hasRole(registrarRole, walletAddress);
    } catch {
      return false;
    }
  }

  public async registerPropertyOnChain(params: {
    contractAddress: string;
    propertyId: string;
    ownerAddress: string;
    metadataHash: string;
  }): Promise<{ txHash: string; blockNumber: number }> {
    if (!this.isMetaMaskInstalled()) {
      throw new Error('MetaMask is not installed.');
    }
    await this.ensureTargetNetwork();
    try {
      const provider = new BrowserProvider((window as any).ethereum);
      const signer = await provider.getSigner();
      const contract = new Contract(params.contractAddress, PROPERTY_REGISTRY_ABI, signer);
      const propertyKey = keccak256(toUtf8Bytes(params.propertyId));
      const tx = await contract.registerProperty(
        propertyKey,
        getAddress(params.ownerAddress),
        params.metadataHash,
      );
      const receipt = await tx.wait();
      if (!receipt || receipt.status !== 1) {
        throw new Error('Smart contract transaction reverted on-chain.');
      }
      return {
        txHash: receipt.hash,
        blockNumber: Number(receipt.blockNumber),
      };
    } catch (err: any) {
      if (err?.code === 4001 || err?.code === 'ACTION_REJECTED') {
        throw new Error('Transaction approval was rejected in MetaMask.');
      }
      throw new Error(err?.shortMessage || err?.message || 'Blockchain transaction failed.');
    }
  }

  public async signTransaction(actionName: string, payload: Record<string, any>): Promise<string> {
    const message = `TokenEstate Transaction Authorization\nAction: ${actionName}\nData: ${JSON.stringify(payload)}`;
    return await this.signMessage(message);
  }
}

export const walletService = new WalletService();

