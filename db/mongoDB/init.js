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
}