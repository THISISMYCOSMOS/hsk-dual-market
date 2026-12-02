import { useEffect, useState } from "react";
import { isAddress, type Address, type EIP1193Provider } from "viem";
import { balances, settlementChain, testnet } from "./network";
type Provider = EIP1193Provider & {
  on?: (event: string, fn: () => void) => void;
  removeListener?: (event: string, fn: () => void) => void;
};
declare global {
  interface Window {
    ethereum?: Provider;
  }
}
export function useWallet() {
  const [account, setAccount] = useState<Address | null>(null);
  const [chain, setChain] = useState<number | null>(null);
  const [holdings, setHoldings] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    const provider = window.ethereum;
    if (!connected || !provider) return;
    let generation = 0;
    const sync = async () => {
      const id = ++generation;
      setAccount(null);
      setChain(null);
      setHoldings([]);
      setError("");
      try {
        const [accounts, network] = await Promise.all([
          provider.request({ method: "eth_accounts" }),
          provider.request({ method: "eth_chainId" }),
        ]);
        if (id !== generation) return;
        if (!accounts[0] || !isAddress(accounts[0])) {
          setConnected(false);
          return;
        }
        const chainId = Number(BigInt(network));
        setAccount(accounts[0]);
        setChain(chainId);
        // Testnet balances are read only when the build opts in to 133 settlement.
        if (chainId === 177 || (chainId === 133 && settlementChain === 133)) {
          const values = await balances(accounts[0], chainId);
          if (id === generation) setHoldings(values);
        }
      } catch (e) {
        if (id === generation) setError(message(e));
      }
    };
    const disconnect = () => setConnected(false);
    void sync();
    provider.on?.("accountsChanged", sync);
    provider.on?.("chainChanged", sync);
    provider.on?.("disconnect", disconnect);
    return () => {
      generation++;
      provider.removeListener?.("accountsChanged", sync);
      provider.removeListener?.("chainChanged", sync);
      provider.removeListener?.("disconnect", disconnect);
    };
  }, [connected]);
  async function toggle() {
    setError("");
    if (connected) {
      setConnected(false);
      setAccount(null);
      setChain(null);
      setHoldings([]);
      return;
    }
    try {
      if (!window.ethereum)
        throw Error("Open an EVM wallet extension and reconnect.");
      await window.ethereum.request({ method: "eth_requestAccounts" });
      setConnected(true);
    } catch (e) {
      setError(message(e));
    }
  }
  async function switchChain(target: number = 177) {
    const chainId = "0x" + target.toString(16);
    try {
      await window.ethereum?.request({
        method: "wallet_switchEthereumChain",
        params: [{ chainId }],
      });
    } catch (e) {
      // 4902: the wallet does not know this chain yet. Only the testnet is ever added.
      if ((e as { code?: number })?.code === 4902 && target === 133) {
        try {
          await window.ethereum?.request({
            method: "wallet_addEthereumChain",
            params: [{ ...testnet, rpcUrls: [...testnet.rpcUrls] }],
          });
        } catch (e2) {
          setError(message(e2));
        }
        return;
      }
      setError(message(e));
    }
  }
  return {
    settlementChain,
    account: connected ? account : null,
    chain: connected ? chain : null,
    holdings: connected ? holdings : [],
    error,
    toggle,
    switchChain,
  };
}
export const message = (e: unknown) =>
  e instanceof Error ? e.message : "Request failed";
