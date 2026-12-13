{
  const market = db.getSiblingDB("market");
 
  const validator = {
    $jsonSchema: {
      bsonType: "object",
      required: [
        "product_id",
        "name",
        "category",
        "price_cents",
        "status",
        "attributes"
      ],
      properties: {
        _id:         { bsonType: "objectId" },
        product_id:  { bsonType: "int" },
        name:        { bsonType: "string" },
        category:    { bsonType: "string" },
        price_cents: { bsonType: "int", minimum: 0 },
        status:      { enum: ["active", "inactive"] },
        tags:        { bsonType: "array", items: { bsonType: "string" } },
        description: { bsonType: "string" },
        attributes:  { bsonType: "object" },
        indexed_at:  { bsonType: "date" }
      }
    }
  };
 
  if (market.getCollectionNames().includes("catalog")) {
    market.runCommand({ collMod: "catalog", validator });
  } else {
    market.createCollection("catalog", { validator });
  }
 
  printjson(market.catalog.createIndex(
    { product_id: 1 },
    { unique: true, name: "uq_catalog_product_id" }
  ));

  // Liste du catalogue (GraphQL products) : filtre sur la catégorie et/ou le statut, tri par product_id.
  // Règle ESR (égalité, tri, plage) : les champs filtrés par égalité d'abord, le champ de tri ensuite.
  // Sert aussi à categories() (distinct sur category).
  printjson(market.catalog.createIndex(
    { category: 1, status: 1, product_id: 1 },
    { name: "idx_catalog_category_status_product" }
  ));
  // Même liste filtrée seulement par statut (ex. produits actifs de toutes catégories).
  printjson(market.catalog.createIndex(
    { status: 1, product_id: 1 },
    { name: "idx_catalog_status_product" }
  ));
  // Recherche par mots (GraphQL products(search:)) dans le nom ET la description, avec $text.
  // Un seul index texte possible par collection. Poids : un mot trouvé dans le nom compte 3 fois plus.
  // default_language "none" : les fiches mélangent français (phrases) et anglais (notes : bergamot, woody),
  // donc pas de racinisation dans une seule langue ; recherche par mot exact, sans accents ni majuscules.
  printjson(market.catalog.createIndex(
    { name: "text", description: "text" },
    { name: "idx_catalog_text", weights: { name: 3, description: 1 }, default_language: "none" }
  ));
}