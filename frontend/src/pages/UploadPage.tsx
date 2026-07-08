import { FormEvent, useEffect, useState } from "react";
import {
  createCustomer,
  listContracts,
  listCustomers,
  listInvoices,
  triggerReconciliation,
  uploadContract,
  uploadInvoicesCsv,
} from "../api/client";
import type { Contract, Customer, Invoice } from "../api/types";

export default function UploadPage() {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState<string>("");
  const [newCustomerName, setNewCustomerName] = useState("");
  const [status, setStatus] = useState<string | null>(null);

  async function refresh() {
    const [c, k, i] = await Promise.all([listCustomers(), listContracts(), listInvoices()]);
    setCustomers(c);
    setContracts(k);
    setInvoices(i);
    if (!selectedCustomerId && c.length > 0) setSelectedCustomerId(c[0].id);
  }

  useEffect(() => {
    refresh().catch((err) => setStatus(String(err)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleCreateCustomer(e: FormEvent) {
    e.preventDefault();
    if (!newCustomerName.trim()) return;
    const customer = await createCustomer(newCustomerName.trim());
    setNewCustomerName("");
    await refresh();
    setSelectedCustomerId(customer.id);
  }

  async function handleContractUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file || !selectedCustomerId) return;
    setStatus("Uploading contract...");
    try {
      await uploadContract(selectedCustomerId, file);
      setStatus(`Contract "${file.name}" uploaded — extraction queued.`);
      await refresh();
    } catch (err) {
      setStatus(String(err));
    }
    e.target.value = "";
  }

  async function handleInvoiceUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file || !selectedCustomerId) return;
    setStatus("Uploading invoices...");
    try {
      const created = await uploadInvoicesCsv(selectedCustomerId, file);
      setStatus(`Imported ${created.length} invoice(s) from "${file.name}".`);
      await refresh();
    } catch (err) {
      setStatus(String(err));
    }
    e.target.value = "";
  }

  async function handleRunReconciliation() {
    if (!selectedCustomerId) return;
    setStatus("Reconciliation run queued...");
    try {
      await triggerReconciliation(selectedCustomerId);
      setStatus("Reconciliation run queued. Check the Finance Review Queue tab shortly.");
    } catch (err) {
      setStatus(String(err));
    }
  }

  const customerContracts = contracts.filter((c) => c.customer_id === selectedCustomerId);
  const customerInvoices = invoices.filter((i) => i.customer_id === selectedCustomerId);

  return (
    <div className="page">
      <h2>Ingestion</h2>

      <section className="card">
        <h3>1. Customer</h3>
        <div className="row">
          <select value={selectedCustomerId} onChange={(e) => setSelectedCustomerId(e.target.value)}>
            <option value="" disabled>
              Select a customer
            </option>
            {customers.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <form onSubmit={handleCreateCustomer} className="row">
            <input
              placeholder="New customer name"
              value={newCustomerName}
              onChange={(e) => setNewCustomerName(e.target.value)}
            />
            <button type="submit">Add customer</button>
          </form>
        </div>
      </section>

      <section className="card">
        <h3>2. Contract upload (PDF or text)</h3>
        {!selectedCustomerId && (
          <p className="status">Select or create a customer above to enable uploads.</p>
        )}
        <input type="file" accept=".pdf,.txt" onChange={handleContractUpload} disabled={!selectedCustomerId} />
        <ul className="list">
          {customerContracts.map((c) => (
            <li key={c.id}>
              {c.source_file.split(/[\\/]/).pop()} — <span className={`badge ${c.status}`}>{c.status}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="card">
        <h3>3. Invoice upload (CSV: invoice_date, description, quantity, unit_price, amount)</h3>
        {!selectedCustomerId && (
          <p className="status">Select or create a customer above to enable uploads.</p>
        )}
        <input type="file" accept=".csv" onChange={handleInvoiceUpload} disabled={!selectedCustomerId} />
        <ul className="list">
          {customerInvoices.map((i) => (
            <li key={i.id}>
              {i.invoice_date} — {i.line_items.length} line item(s)
            </li>
          ))}
        </ul>
      </section>

      <section className="card">
        <h3>4. Run reconciliation</h3>
        <button className="primary" onClick={handleRunReconciliation} disabled={!selectedCustomerId}>
          Run reconciliation for this customer
        </button>
      </section>

      {status && <p className="status">{status}</p>}
    </div>
  );
}
