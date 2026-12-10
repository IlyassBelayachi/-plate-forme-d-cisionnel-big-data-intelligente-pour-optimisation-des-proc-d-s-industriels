from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession

builder = (
    SparkSession.builder.appName("smoke_delta")
    .master("local[4]")
    .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
    .config("spark.sql.catalog.spark_catalog",
            "org.apache.spark.sql.delta.catalog.DeltaCatalog")
    .config("spark.driver.memory", "2g")
)
spark = configure_spark_with_delta_pip(builder).getOrCreate()
spark.sparkContext.setLogLevel("WARN")

chemin = "/app/lakehouse/_smoke_test"
spark.range(5).write.format("delta").mode("overwrite").save(chemin)
df = spark.read.format("delta").load(chemin)
print("Lignes lues :", df.count())
df.show()
spark.stop()