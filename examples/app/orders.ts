const SHOPIFY_API_VERSION = "2026-04";

export async function orders(shop: string, token: string) {
  const url = `https://${shop}.myshopify.com/admin/api/${SHOPIFY_API_VERSION}/graphql.json`;
  const query = "{ orders(first: 50) { nodes { id name } } }";
  const answer = await fetch(url, { method: "POST", headers: { "X-Shopify-Access-Token": token }, body: JSON.stringify({ query }) });
  return answer.json();
}
